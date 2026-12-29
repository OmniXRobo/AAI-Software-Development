/* Formats code in a worker of the browser, so that the page stays quick. Message: { id, kind, text }; answer: { id, text } or
   { id, error, line }. */
import { format } from "prettier/standalone";
import * as html from "prettier/plugins/html";
import * as css from "prettier/plugins/postcss";
import * as babel from "prettier/plugins/babel";
import * as typescript from "prettier/plugins/typescript";
import * as estree from "prettier/plugins/estree";
import * as php from "@prettier/plugin-php/standalone";
import java from "prettier-plugin-java";
import * as xml from "@prettier/plugin-xml";
import { csharp } from "./csharp.js";

const plugins = [html, css, babel, typescript, estree, php.default || php, java, xml.default || xml];
const four = { tabWidth: 4, printWidth: 120 }, two = { tabWidth: 2, printWidth: 120 };
const KINDS = {
  html: { parser: "html", ...two }, css: { parser: "css", ...two }, javascript: { parser: "babel", ...two }, typescript: { parser: "typescript", ...two },
  json: { parser: "json", ...two }, xml: { parser: "xml", ...two, xmlWhitespaceSensitivity: "preserve", bracketSameLine: true }, java: { parser: "java", ...four }, php: { parser: "php", ...four, phpVersion: "8.2", braceStyle: "per-cs" },
};
export const run = async (kind, text) => (kind === "csharp" ? csharp(text) : format(text, { ...KINDS[kind], endOfLine: "lf", plugins }));
if (typeof WorkerGlobalScope !== "undefined") {
  self.onmessage = async ({ data }) => {
    try { self.postMessage({ id: data.id, text: await run(data.kind, data.text) }); } catch (e) {
      self.postMessage({ id: data.id, error: String(e.message || e).split("\n")[0].replace(/\s*\(\d+:\d+\)$/, "").slice(0, 300), line: (e.loc && e.loc.start && e.loc.start.line) || Number((/line: (\d+)/.exec(e.message) || [])[1]) || 0 });
    }
  };
} else globalThis.AAIFormat = run;
