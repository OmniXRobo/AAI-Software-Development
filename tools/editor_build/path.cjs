// The PHP formatter only joins names; it never opens a file in the browser.
module.exports = { join: (...parts) => parts.join("/"), resolve: (...parts) => parts.join("/"), dirname: (p) => p.replace(/\/[^/]*$/, ""), extname: (p) => (/\.[^./]*$/.exec(p) || [""])[0], basename: (p) => p.split("/").pop(), sep: "/" };
