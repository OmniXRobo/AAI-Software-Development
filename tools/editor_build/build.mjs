/* Makes aai/web/static/vendor/: the code editor and the formatter of the Development Workspace, each one file without any
   request to the internet. Needed only to change their version:  cd tools/editor_build && npm ci && npm run build */
import { build } from "esbuild";
import fs from "node:fs";
const out = "../../aai/web/static/vendor/", packages = new Map();
for (const name of ["editor", "format"]) {
  const r = await build({ entryPoints: [`${name}.js`], outfile: `${out}${name}.js`, bundle: true, minify: true, format: "iife", target: "es2022", legalComments: "none", charset: "ascii",
    metafile: true, alias: { fs: "./empty.cjs", path: "./path.cjs" }, define: { "process.env.NODE_ENV": '"production"' }, banner: { js: "/* Made by tools/editor_build. Licences: LICENSES.txt */" } });
  for (const file of Object.keys(r.metafile.inputs)) {
    const m = /^(.*node_modules\/(?:@[^/]+\/)?[^/]+)\//.exec(file);
    if (m && !packages.has(m[1])) packages.set(m[1], JSON.parse(fs.readFileSync(`${m[1]}/package.json`, "utf8")));
  }
}
const texts = [...packages].sort((a, b) => a[1].name.localeCompare(b[1].name)).map(([folder, p]) => {
  const file = fs.readdirSync(folder).find((f) => /^(licen[cs]e|copying)/i.test(f));
  return `${p.name} ${p.version} (${p.license})\n${"=".repeat(60)}\n${file ? fs.readFileSync(`${folder}/${file}`, "utf8").trim() : `Licence: ${p.license}. ${p.homepage || ""}`}\n`;
});
fs.writeFileSync(`${out}LICENSES.txt`, texts.join("\n\n"));
console.log([...packages.values()].map((p) => `${p.name} ${p.version} ${p.license}`).join("\n"));
