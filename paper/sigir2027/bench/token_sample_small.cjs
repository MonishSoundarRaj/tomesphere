// eLife and F1000Research rows for the token sample (token_sample.cjs scans too slowly for small
// sources): all ids of the source, then 75 at random. Read-only. Appends to data/token_sample.tsv.
//   node --env-file=<env> token_sample_small.cjs >> data/token_sample.tsv
const { Client } = require("/tmp/tomesphere-bench/node_modules/pg");

(async () => {
  const c = new Client({ connectionString: process.env.NEON_DATABASE_URL });
  await c.connect();
  for (const src of ["elife", "f1000"]) {
    const ids = (await c.query("select id from papers where source = $1", [src])).rows.map((r) => r.id);
    for (let i = ids.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [ids[i], ids[j]] = [ids[j], ids[i]];
    }
    for (const id of ids.slice(0, 75)) console.log(`${src}\t${id}`);
    console.error(src, ids.length);
  }
  await c.end();
})();
