// Random sample of papers per publisher (by DOI prefix) for the publisher-access study.
// Read-only. Out: sample.tsv (publisher, doi, id, title).
//   node --env-file=<env> sample.cjs > sample.tsv
const { Client } = require("/tmp/tomesphere-bench/node_modules/pg");

const N = Number(process.env.N || 40);  // N=200 for the larger run (sample200.tsv)
// PMC papers are open access, so their publisher pages are open too.
const PREFIXES = [
  ["Elsevier", "10.1016/", "pmc"], ["Springer", "10.1007/", "pmc"], ["BMC", "10.1186/", "pmc"],
  ["Nature Portfolio", "10.1038/", "pmc"], ["Wiley", "10.1002/", "pmc"], ["PLOS", "10.1371/", "pmc"],
  ["Frontiers", "10.3389/", "pmc"], ["MDPI", "10.3390/", "pmc"], ["Oxford UP", "10.1093/", "pmc"],
  ["Taylor & Francis", "10.1080/", "pmc"], ["SAGE", "10.1177/", "pmc"],
];
// Repositories and preprint servers, by Tomesphere source (fetched at their own sites).
const SOURCES = [["arXiv", "arxiv"], ["PMC", "pmc"], ["bioRxiv", "biorxiv"], ["medRxiv", "medrxiv"],
  ["eLife", "elife"], ["F1000Research", "f1000"]];

(async () => {
  const c = new Client({ connectionString: process.env.NEON_DATABASE_URL });
  await c.connect();
  await c.query("BEGIN READ ONLY");
  await c.query("SET LOCAL statement_timeout = '120s'");
  for (const [pub, prefix, source] of PREFIXES) {
    const r = await c.query(
      `select id, doi, title from papers tablesample system (5)
       where source = $1 and doi like $2 and title is not null order by random() limit $3`,
      [source, prefix + "%", N],
    );
    for (const row of r.rows) {
      console.log([pub, row.doi, row.id, row.title.replace(/\s+/g, " ")].join("\t"));
    }
    console.error(pub, r.rows.length);
  }
  for (const [pub, source] of SOURCES) {
    const r = await c.query(
      `select id, doi, title from papers tablesample system (5)
       where (source = $1 or ($1 = 'arxiv' and source is null)) and title is not null order by random() limit $2`,
      [source, N],
    );
    for (const row of r.rows) {
      console.log([pub, row.doi || "", row.id, row.title.replace(/\s+/g, " ")].join("\t"));
    }
    console.error(pub, r.rows.length);
  }
  await c.query("ROLLBACK");
  await c.end();
})().catch((e) => { console.error("ERR", e.message); process.exit(1); });
