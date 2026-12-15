"""Job queue for the benchmark runs, so the account stays under Workers AI's rate limit: at most MAX_RUNS inspect
runs at a time and at most PER_MODEL per model (counting runs started elsewhere, e.g. by lane.sh). A job whose log
finished is skipped; one whose log was interrupted is resumed with inspect eval-retry; others start fresh.

    .venv/bin/python -u tomebench/jobqueue.py >> logs/console/tb_queue.txt 2>&1
"""
import glob
import os
import re
import subprocess
import time

from inspect_ai.log import read_eval_log

BENCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_RUNS, PER_MODEL = int(os.environ.get("MAX_RUNS", 6)), int(os.environ.get("PER_MODEL", 2))
DS, GO, GE, QW = ("@cf/deepseek-ai/deepseek-v4.1-flash-1017", "@cf/openai/gpt-oss-120b",
                  "@cf/google/gemma-4-26b-a4b-it", "@cf/qwen/qwen3.8-27b")
OFF, NONE = ["-S", "backend=offline"], ["-S", "tools=false"]
GL = "@cf/zai-org/glm-5.3"
FTA = ["-S", "backend=offline_fta"]
OPEN, FTREC = ["-S", "backend=open"], ["-S", "backend=offline_fta_rec"]
OPENC = ["-S", "backend=open_cit"]
# The open back end covers PubMed / PMC / preprints, not arXiv, so its cite runs use the 100 cite questions whose
# cited papers are biomedical (data/tomebench/cite_bio_ids.txt); every read question is biomedical.
CITE_BIO = ["--sample-id", open(os.path.join(BENCH, "data", "tomebench", "cite_bio_ids.txt")).read().strip()]
GLM_ARGS = ["--reasoning-effort", "low"]
# (lane, model, family, solver args), most needed first. Since 2026-11-23 the main back end is the offline tools with
# search over the whole snapshot's full text (fta, :7913); the title/abstract-search runs (off) started by lane.sh stay
# as the comparison. GLM wrote the read questions, so it has no read runs. Europe PMC + OpenAlex (open) runs with two
# models. Then: tool ablations, record lookup on the corrected links (fta_rec, :7914), two repeats of the main
# registry run, and Qwen on fta last (the most expensive model per question).
JOBS = [
    ("ds_fta", DS, "registry", FTA), ("ds_open", DS, "registry", OPEN),
    ("gl_fta", GL, "registry", FTA + GLM_ARGS), ("gl_open", GL, "registry", OPEN + GLM_ARGS),
    ("go_fta", GO, "registry", FTA), ("ge_fta", GE, "registry", FTA),
    ("ds_fta", DS, "cite", FTA), ("ds_openc", DS, "cite", OPENC + CITE_BIO),
    ("gl_fta", GL, "cite", FTA + GLM_ARGS), ("gl_openc", GL, "cite", OPENC + CITE_BIO + GLM_ARGS),
    ("go_fta", GO, "cite", FTA), ("ge_fta", GE, "cite", FTA),
    ("ds_fta", DS, "read", FTA), ("ds_openc", DS, "read", OPENC),
    ("go_fta", GO, "read", FTA), ("ge_fta", GE, "read", FTA),
    *[(lane, m, "read", NONE) for lane, m in (("ds_none", DS), ("go_none", GO), ("ge_none", GE), ("qw_none", QW))],
    *[("ds_fta_abl_search", DS, f, FTA + ["-S", "only=search_papers"]) for f in ("registry", "cite", "read")],
    *[("ds_fta_abl_sft", DS, f, FTA + ["-S", "only=search_papers,get_paper,get_full_text"]) for f in ("registry", "cite", "read")],
    ("ds_fta_rec", DS, "registry", FTREC),
    ("ds_fta_r2", DS, "registry", FTA), ("ds_fta_r3", DS, "registry", FTA),
    ("ds_off", DS, "read", OFF),
    ("qw_fta", QW, "registry", FTA), ("qw_fta", QW, "cite", FTA),
    # 2026-11-23: fill the grid. Europe PMC for gpt-oss, Gemma and Qwen (registry on :7902 as for DeepSeek and GLM;
    # cite on the biomedical 100 and read with the citation tools, :7906), Qwen read on full text, and the rest of
    # DeepSeek's title/abstract cite run (resumed).
    ("go_open", GO, "registry", OPEN), ("go_openc", GO, "cite", OPENC + CITE_BIO), ("go_openc", GO, "read", OPENC),
    ("ge_open", GE, "registry", OPEN), ("ge_openc", GE, "cite", OPENC + CITE_BIO), ("ge_openc", GE, "read", OPENC),
    ("qw_fta", QW, "read", FTA),
    ("qw_open", QW, "registry", OPEN), ("qw_openc", QW, "cite", OPENC + CITE_BIO), ("qw_openc", QW, "read", OPENC),
    ("ds_off", DS, "cite", OFF),
]
OPEN_MAX = int(os.environ.get("OPEN_MAX", 3))  # Europe PMC runs at once (it slows down under load)


def running() -> list[tuple[str, str, str]]:
    """(lane, family, model) of every inspect run going now, from the process list."""
    out = subprocess.run(["ps", "-eo", "command"], capture_output=True, text=True).stdout.splitlines()
    runs = []
    for line in out:
        if "inspect eval " in line and "--log-dir" in line:
            lane = re.search(r"--log-dir logs/tb/(\S+)", line)
            fam = re.search(r"tasks\.py@(\w+)", line)
            model = re.search(r"cloudflare/(\S+)", line)
            runs.append((lane.group(1) if lane else "?", fam.group(1) if fam else "?", model.group(1) if model else "?"))
        elif "inspect eval-retry" in line:
            m = re.search(r"logs/tb/([^/]+)/\S+_(registry|cite|read)_", line)
            runs.append((m.group(1), m.group(2), RETRY_MODEL.get(m.group(0), "?")) if m else ("?", "?", "?"))
    return runs


RETRY_MODEL: dict[str, str] = {}


def state(lane: str, fam: str) -> tuple[str, str | None]:
    """done | partial (with the log to resume) | new."""
    logs = sorted(glob.glob(f"{BENCH}/logs/tb/{lane}/*_{fam}_*.eval"))
    best = None
    for p in logs:
        try:
            log = read_eval_log(p, header_only=True)
        except Exception:
            continue
        if log.status == "success":
            return "done", p
        best = p
    return ("partial", best) if best else ("new", None)


def start(job, how, log):
    lane, model, fam, args = job
    solver = "read_qa" if fam == "read" else "find_all"
    n = "8" if "tools=false" in args else "4"
    con = open(f"{BENCH}/logs/console/tb_{lane}.txt", "a")
    con.write(f"== {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} queue {how} {lane} {fam} {model} {' '.join(args)}\n")
    con.flush()
    if how == "partial":
        RETRY_MODEL[re.search(r"logs/tb/[^/]+/\S+_(registry|cite|read)_", log).group(0)] = model
        cmd = ["tomebench/run_retry.sh", log, "--max-samples", n]
    else:
        cmd = ["./run_eval.sh", model, f"tomebench/tasks.py@{fam}", f"tomebench/agent.py@{solver}", f"logs/tb/{lane}",
               *args, "--max-samples", n]
    return subprocess.Popen(cmd, cwd=BENCH, stdout=con, stderr=subprocess.STDOUT)


def main():
    procs = {}
    while True:
        for k, p in list(procs.items()):
            if p.poll() is not None:
                print(time.strftime("%H:%M:%S"), "finished", k, "exit", p.returncode, flush=True)
                del procs[k]
        runs = running()
        busy = {(lane, fam) for lane, fam, _ in runs} | set(procs)
        todo = []
        for job in JOBS:
            lane, model, fam, _ = job
            if (lane, fam) in busy:
                continue
            st, log = state(lane, fam)
            if st != "done":
                todo.append((job, st, log))
        if not todo and not procs:
            print(time.strftime("%H:%M:%S"), "queue empty", flush=True)
            return
        for job, st, log in todo:
            runs = running()
            if len(runs) >= MAX_RUNS or sum(1 for _, _, m in runs if m == job[1]) >= PER_MODEL:
                continue
            if "_open" in job[0] and sum(1 for lane, _, _ in runs if "_open" in lane) >= OPEN_MAX:
                continue
            print(time.strftime("%H:%M:%S"), "start", st, job[0], job[2], flush=True)
            procs[(job[0], job[2])] = start(job, st, log)
            time.sleep(20)  # let the process appear in ps before counting again
        time.sleep(90)


if __name__ == "__main__":
    main()
