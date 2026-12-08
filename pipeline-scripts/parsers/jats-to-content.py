#!/usr/bin/env python3
"""JATS XML → per-paper JSON {body_md, body_html, captions, references, ...} written to R2.

Streams .meca files from a PUBLIC bucket (free same-region transfer), extracts JATS XML,
converts to a rich JSON per paper, uploads to R2.

Env vars:
  SOURCE        = biorxiv | medrxiv | pmc
  SOURCE_BUCKET = s3://biorxiv-src-monthly  (no s3:// prefix needed)
  SOURCE_PREFIX = Back_Content/ (optional filter)
  R2_BUCKET     = tomesphere-images
  R2_PREFIX     = content/biorxiv/
  WORKERS       = 4
  REQUESTER_PAYS= 1
  MAX_PAPERS    = 0 (no limit) — set to small number for testing
"""
import os, sys, io, json, time, re, zipfile, gzip, logging, gc
from concurrent.futures import ThreadPoolExecutor, as_completed
from lxml import etree
import boto3
from botocore.config import Config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger()

SOURCE = os.environ.get("SOURCE", "biorxiv")
SOURCE_BUCKET = os.environ.get("SOURCE_BUCKET", "biorxiv-src-monthly")
SOURCE_PREFIX = os.environ.get("SOURCE_PREFIX", "")
R2_BUCKET = os.environ.get("R2_BUCKET", "tomesphere-images")
R2_PREFIX = os.environ.get("R2_PREFIX", f"content/{SOURCE}/")
R2_PUBLIC_URL = os.environ.get("R2_PUBLIC_URL", "https://images.tomesphere.com")
WORKERS = int(os.environ.get("WORKERS", "4"))
REQUESTER_PAYS = os.environ.get("REQUESTER_PAYS", "1") == "1"
MAX_PAPERS = int(os.environ.get("MAX_PAPERS", "0"))

# S3 source client (with optional requester-pays)
s3_args = {"config": Config(max_pool_connections=32)}
src_extra = {"RequestPayer": "requester"} if REQUESTER_PAYS else {}
s3 = boto3.client("s3", **s3_args)

# R2 client (uses different credentials from env)
r2 = boto3.client(
    "s3",
    endpoint_url=os.environ.get("R2_ENDPOINT", f"https://{os.environ.get('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com"),
    aws_access_key_id=os.environ.get("R2_ACCESS_KEY_ID"),
    aws_secret_access_key=os.environ.get("R2_SECRET_ACCESS_KEY"),
    config=Config(max_pool_connections=32),
    region_name="auto",
)


def text_of(el):
    """Get all text inside an element, joined."""
    if el is None: return ""
    return "".join(el.itertext()).strip()


def parse_xref(el, target_to_label):
    """Convert inline <xref> citations to MD-style link."""
    rid = el.get("rid", "")
    ref_type = el.get("ref-type", "")
    label = (text_of(el) or "?").strip()
    if ref_type == "bibr" and rid:
        return f"[{label}](#{rid})"
    elif ref_type in ("fig", "table") and rid:
        return f"[{label}](#{rid})"
    return label


def render_element_md(el):
    """Render an element to MD (recursive)."""
    if el is None: return ""
    tag = etree.QName(el).localname
    parts = []
    # Element prefix text
    if el.text:
        parts.append(el.text)
    for child in el:
        ctag = etree.QName(child).localname
        if ctag == "xref":
            parts.append(parse_xref(child, {}))
        elif ctag == "bold":
            parts.append(f"**{render_element_md(child)}**")
        elif ctag == "italic":
            parts.append(f"*{render_element_md(child)}*")
        elif ctag == "sup":
            parts.append(f"^{render_element_md(child)}^")
        elif ctag == "sub":
            parts.append(f"_{render_element_md(child)}_")
        elif ctag == "ext-link":
            href = child.get("{http://www.w3.org/1999/xlink}href") or child.get("href", "")
            txt = render_element_md(child) or href
            parts.append(f"[{txt}]({href})")
        elif ctag == "inline-formula" or ctag == "disp-formula":
            # Stub equation as $...$
            mml = child.find(".//{*}math")
            if mml is not None:
                latex_alt = child.find(".//{*}tex-math")
                txt = (text_of(latex_alt) or "[eqn]").strip()
                parts.append(f" ${txt}$ " if ctag == "inline-formula" else f"\n\n$$\n{txt}\n$$\n\n")
            else:
                parts.append("[eqn]")
        elif ctag == "list":
            parts.append("\n" + render_list_md(child) + "\n")
        else:
            parts.append(render_element_md(child))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def render_list_md(list_el):
    items = []
    list_type = list_el.get("list-type", "bullet")
    for i, item in enumerate(list_el.findall("{*}list-item")):
        prefix = f"{i+1}. " if list_type in ("order", "ordered") else "- "
        text = render_element_md(item).strip()
        items.append(prefix + text)
    return "\n".join(items)


def render_table_html(tw):
    """Extract `<table-wrap>` inner table as HTML string."""
    table = tw.find("{*}table")
    if table is None:
        return None
    # Strip namespaces for clean HTML
    for el in table.iter():
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
        # remove all attributes
        for a in list(el.attrib):
            if a not in ("rowspan", "colspan", "scope", "align"):
                el.attrib.pop(a, None)
    return etree.tostring(table, pretty_print=False, encoding="unicode")


def fig_image_url(fig_el, paper_id, source):
    """Build the R2 public URL for the figure image (always .jpg)."""
    graphic = fig_el.find(".//{*}graphic")
    if graphic is None:
        return None
    href = graphic.get("{http://www.w3.org/1999/xlink}href") or graphic.get("href", "")
    if not href: return None
    # Strip any existing extension (TIFs were converted to JPGs during the figure-extraction pass)
    href = href.rsplit(".", 1)[0]
    if source == "biorxiv" or source == "medrxiv":
        doi_parts = paper_id.split("/")
        if len(doi_parts) == 2:
            return f"{R2_PUBLIC_URL}/figures/{source}/{doi_parts[0]}/{doi_parts[1]}/{href}.jpg"
    elif source == "pmc":
        return f"{R2_PUBLIC_URL}/figures/{source}/{paper_id}/{href}.jpg"
    return None


def parse_jats(xml_bytes, source):
    """Parse a JATS XML, return rich dict."""
    parser = etree.XMLParser(recover=True, huge_tree=True, no_network=True)
    root = etree.fromstring(xml_bytes, parser=parser)
    if root is None:
        return None

    # ---- Front matter ----
    article_meta = root.find(".//{*}article-meta")
    if article_meta is None:
        return None

    # DOI / IDs
    doi = None
    pmid = None
    pmcid = None
    for aid in article_meta.findall(".//{*}article-id"):
        if aid.get("pub-id-type") == "doi":
            doi = (aid.text or "").strip().lower()
        elif aid.get("pub-id-type") == "pmid":
            pmid = (aid.text or "").strip()
        elif aid.get("pub-id-type") == "pmc":
            pmcid = (aid.text or "").strip()
    if not doi and not pmcid:
        return None

    paper_id = doi or pmcid

    title_el = article_meta.find(".//{*}title-group/{*}article-title")
    title = text_of(title_el)

    # Authors
    authors = []
    for contrib in article_meta.findall(".//{*}contrib-group/{*}contrib[@contrib-type='author']"):
        name = contrib.find("{*}name")
        if name is None: continue
        surname = text_of(name.find("{*}surname"))
        given = text_of(name.find("{*}given-names"))
        full_name = f"{given} {surname}".strip()
        orcid_el = contrib.find(".//{*}contrib-id[@contrib-id-type='orcid']")
        orcid = text_of(orcid_el).replace("http://orcid.org/", "").replace("https://orcid.org/", "")
        emails = [text_of(e) for e in contrib.findall(".//{*}email")]
        # Affiliation via xref
        affs = []
        for xref in contrib.findall("{*}xref[@ref-type='aff']"):
            rid = xref.get("rid", "")
            aff = article_meta.find(f".//{{*}}aff[@id='{rid}']")
            if aff is not None:
                affs.append(text_of(aff)[:200])
        authors.append({
            "name": full_name,
            "orcid": orcid or None,
            "emails": emails or None,
            "affiliations": affs or None,
        })

    # Abstract
    abstract_el = article_meta.find(".//{*}abstract")
    abstract = text_of(abstract_el)[:5000] if abstract_el is not None else ""

    # Date
    date = None
    for pd in article_meta.findall(".//{*}pub-date"):
        y = pd.find("{*}year")
        m = pd.find("{*}month")
        d = pd.find("{*}day")
        if y is not None:
            date = f"{text_of(y)}-{text_of(m) or '01':>02}-{text_of(d) or '01':>02}"
            break

    # Journal
    journal_meta = root.find(".//{*}journal-meta")
    journal = ""
    if journal_meta is not None:
        jt = journal_meta.find(".//{*}journal-title")
        journal = text_of(jt)

    # License
    license_url = None
    for license_el in article_meta.findall(".//{*}license"):
        license_url = license_el.get("{http://www.w3.org/1999/xlink}href") or license_el.get("href")
        if license_url: break

    # Funding
    funding = []
    for fund in article_meta.findall(".//{*}funding-source"):
        funding.append(text_of(fund)[:200])
    for award in article_meta.findall(".//{*}award-id"):
        funding.append({"award_id": text_of(award)})

    # Keywords
    keywords = []
    for kw_group in article_meta.findall(".//{*}kwd-group"):
        for kw in kw_group.findall(".//{*}kwd"):
            keywords.append(text_of(kw))

    # ---- Body extraction ----
    body_el = root.find(".//{*}body")
    body_md_parts = []
    figures = []
    tables = []
    equations = []

    def walk_sec(sec, level=2):
        title = sec.find("{*}title")
        if title is not None:
            t = text_of(title)
            if t:
                body_md_parts.append(f"\n{'#' * level} {t}\n")
        for child in sec:
            ctag = etree.QName(child).localname
            if ctag == "title":
                continue
            elif ctag == "sec":
                walk_sec(child, level + 1)
            elif ctag == "p":
                body_md_parts.append("\n" + render_element_md(child).strip() + "\n")
            elif ctag == "fig":
                fid = child.get("id", f"F{len(figures)+1}")
                label = text_of(child.find("{*}label"))
                cap_el = child.find("{*}caption")
                caption = text_of(cap_el) if cap_el is not None else ""
                url = fig_image_url(child, paper_id, source)
                figures.append({"id": fid, "label": label, "caption": caption, "url": url})
                # Emit MD image
                alt = label or fid
                body_md_parts.append(f"\n![{alt}]({url or ''})\n\n*{caption}*\n")
            elif ctag == "table-wrap":
                tid = child.get("id", f"T{len(tables)+1}")
                label = text_of(child.find("{*}label"))
                cap_el = child.find("{*}caption")
                caption = text_of(cap_el) if cap_el is not None else ""
                html = render_table_html(child)
                tables.append({"id": tid, "label": label, "caption": caption, "html": html})
                body_md_parts.append(f"\n**{label}: {caption}**\n\n{html or ''}\n")
            elif ctag == "disp-formula":
                eid = child.get("id", f"E{len(equations)+1}")
                label = text_of(child.find("{*}label"))
                tex = child.find(".//{*}tex-math")
                tex_str = text_of(tex)
                mml = child.find(".//{*}math")
                mml_str = etree.tostring(mml, encoding="unicode") if mml is not None else None
                equations.append({"id": eid, "label": label, "latex": tex_str, "mathml": mml_str})
                body_md_parts.append(f"\n$$\n{tex_str or '[eqn]'}\n$$\n")
            else:
                body_md_parts.append("\n" + render_element_md(child).strip() + "\n")

    if body_el is not None:
        for child in body_el:
            ctag = etree.QName(child).localname
            if ctag == "sec":
                walk_sec(child, 2)
            elif ctag == "p":
                body_md_parts.append("\n" + render_element_md(child).strip() + "\n")

    body_md = "\n".join(p for p in body_md_parts if p.strip())

    # References
    references = []
    for ref in root.findall(".//{*}ref"):
        rid = ref.get("id", f"B{len(references)+1}")
        cit = ref.find("{*}mixed-citation") or ref.find("{*}element-citation")
        if cit is None: continue
        ref_text = text_of(cit)[:500]
        # Try to extract DOI / PMID
        ref_doi = None
        ref_pmid = None
        for pid in cit.findall(".//{*}pub-id"):
            if pid.get("pub-id-type") == "doi":
                ref_doi = (pid.text or "").strip().lower()
            elif pid.get("pub-id-type") == "pmid":
                ref_pmid = (pid.text or "").strip()
        references.append({"id": rid, "text": ref_text, "doi": ref_doi, "pmid": ref_pmid})

    return {
        "doi": doi,
        "pmcid": pmcid,
        "pmid": pmid,
        "source": source,
        "title": title,
        "authors": authors,
        "abstract": abstract,
        "date": date,
        "journal": journal,
        "license_url": license_url,
        "funding": funding,
        "keywords": keywords,
        "body_md": body_md,
        "figures": figures,
        "tables": tables,
        "equations": equations,
        "references": references,
        "n_figures": len(figures),
        "n_tables": len(tables),
        "n_equations": len(equations),
        "n_references": len(references),
        "body_md_length": len(body_md),
    }


def process_meca(key):
    """Download a .meca, extract JATS XML, parse, upload to R2."""
    try:
        body = s3.get_object(Bucket=SOURCE_BUCKET, Key=key, **src_extra)["Body"].read()
    except Exception as e:
        return key, "err_download", str(e)[:200]
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
        names = z.namelist()
        # Find the main XML — biorxiv: content/{paper}.xml; pmc: bundle of files
        xml_name = None
        for n in names:
            n_lower = n.lower()
            if not n.endswith(".xml"): continue
            base = n.rsplit("/", 1)[-1]
            if base in ("manifest.xml", "directives.xml", "transfer.xml"): continue
            # Accept any other XML — first one wins
            xml_name = n
            break
        if not xml_name:
            return key, "err_no_xml", f"names={names[:5]}"
        xml_bytes = z.read(xml_name)
    except Exception as e:
        return key, "err_extract", str(e)[:200]
    try:
        rec = parse_jats(xml_bytes, SOURCE)
        if rec is None:
            return key, "err_parse", None
    except Exception as e:
        return key, "err_parse_exc", str(e)
    try:
        out_key = f"{R2_PREFIX}{rec.get('doi') or rec.get('pmcid')}.json"
        body_bytes = json.dumps(rec).encode("utf-8")
        r2.put_object(Bucket=R2_BUCKET, Key=out_key, Body=body_bytes, ContentType="application/json")
        return key, "ok", out_key
    except Exception as e:
        return key, "err_upload", str(e)[:300]


def list_source_keys():
    """List all .meca keys in source bucket."""
    keys = []
    pag = s3.get_paginator("list_objects_v2")
    kwargs = {"Bucket": SOURCE_BUCKET, "Prefix": SOURCE_PREFIX}
    if REQUESTER_PAYS: kwargs["RequestPayer"] = "requester"
    for page in pag.paginate(**kwargs):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(".meca"):
                keys.append(obj["Key"])
    return keys


def main():
    log.info(f"JATS converter starting: source={SOURCE} bucket={SOURCE_BUCKET} prefix={SOURCE_PREFIX}")
    log.info(f"Output: r2://{R2_BUCKET}/{R2_PREFIX}")
    log.info(f"Workers={WORKERS}, max_papers={MAX_PAPERS}")
    t0 = time.time()
    keys = list_source_keys()
    log.info(f"{len(keys)} source files found in {time.time()-t0:.0f}s")
    if MAX_PAPERS:
        keys = keys[:MAX_PAPERS]
        log.info(f"  limited to first {MAX_PAPERS} for testing")

    n_ok = n_err = 0
    err_types = {}
    BATCH = WORKERS * 4
    t0 = time.time()
    for i in range(0, len(keys), BATCH):
        batch = keys[i:i+BATCH]
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for k, status, info in pool.map(process_meca, batch):
                if status == "ok":
                    n_ok += 1
                else:
                    n_err += 1
                    err_types[status] = err_types.get(status, 0) + 1
                    if n_err < 5 or n_err % 100 == 0:
                        log.warning(f"  {status} for {k}: {info[:100] if info else ''}")
        done = i + len(batch)
        if done % (BATCH * 5) == 0 or done == len(keys):
            elapsed = time.time() - t0
            rate = done / elapsed
            eta = (len(keys) - done) / rate
            log.info(f"  [{done}/{len(keys)}] {n_ok} ok, {n_err} err ({rate:.1f}/s, eta {eta/60:.0f}min)")

    log.info(f"=== DONE: {n_ok} ok, {n_err} err in {(time.time()-t0)/60:.1f}min ===")
    log.info(f"Error breakdown: {err_types}")
    # Also upload our log to AWS S3 for post-mortem
    try:
        with open("/home/ec2-user/jats.log") as f:
            log_body = f.read()
        # Upload to default S3 (uses default creds) — not R2
        import boto3 as _b
        aws_s3 = _b.client("s3", region_name="us-east-1")
        aws_s3.put_object(Bucket="tomesphere-papers", Key=f"logs/jats-{SOURCE}-{int(time.time())}.log",
                          Body=log_body.encode("utf-8"))
        log.info("uploaded log to s3://tomesphere-papers/logs/")
    except Exception as e:
        log.warning(f"log upload failed: {e}")


if __name__ == "__main__":
    main()
