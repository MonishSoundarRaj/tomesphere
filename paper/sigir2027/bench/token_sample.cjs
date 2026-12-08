// Random papers per source for the token-cost table (250 arXiv, 250 PMC, 200 bioRxiv, 150 medRxiv,
// 75 eLife, 75 F1000Research). Read-only. Out: data/token_sample.tsv (source, id).
//   node --env-file=<env> token_sample.cjs > data/token_sample.tsv
const { Client } = require("/tmp/tomesphere-bench/node_modules/pg");

const N = { arxiv: 250, pmc: 250, biorxiv: 200, medrxiv: 150, elife: 75, f1000: 75 };
(async () => {
  const c = new Client({ connectionString: process.env.NEON_DATABASE_URL });
  await c.connect();
  for (const [src, n] of Object.entries(N)) {
    const where = src === "arxiv" ? "source is null" : "source = $1";
    const r = await c.query(
      `select id from papers tablesample system (${src === "elife" || src === "f1000" ? 20 : 0.5}) where ${where} order by random() limit ${n}`,
      src === "arxiv" ? [] : [src]
    );
    for (const row of r.rows) console.log(`${src}\t${row.id}`);
    console.error(src, r.rows.length);
  }
  await c.end();
})();
