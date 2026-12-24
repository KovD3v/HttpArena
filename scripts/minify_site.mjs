// Minifies the scripts and stylesheets of the laid-out site in place: they are written with
// their reasons beside them, which every visitor would otherwise load. Run by assemble_site.sh
// on the tree it laid out, before precompress_site.mjs.
//
//   npm ci --prefix scripts             once, for esbuild
//   node scripts/minify_site.mjs <site dir>
//
// The site's own code only: board.js and what is under assets/. Not assets/vendor/, which stays
// as its authors publish it, and not the data at the root (data.js, search.js), which has no
// whitespace to lose. No bundling, no lowering to older browsers, and the names of a script's
// globals stay, so the files work as they are written.
//
// Without esbuild a local build goes on with the files as they are; in CI that is an error, so
// a publish never quietly goes out without it.

import { readdir, readFile, writeFile } from "node:fs/promises";
import { extname, join, relative, sep } from "node:path";

const root = process.argv[2];

if (!root) {
    console.error("usage: node scripts/minify_site.mjs <site dir>");
    process.exit(2);
}

let esbuild;

try {
    esbuild = (await import("esbuild")).default;
} catch (e) {
    if (e.code !== "ERR_MODULE_NOT_FOUND") {
        throw e;
    }

    const hint = "minify_site: esbuild is not installed (npm ci --prefix scripts)";

    if (process.env.CI) {
        console.error(hint);
        process.exit(1);
    }

    console.warn(`${hint} - scripts and styles stay as they are`);
    process.exit(0);
}

const assets = join(root, "assets"), vendor = join(assets, "vendor") + sep;

const files = (await readdir(assets, { recursive: true, withFileTypes: true }))
    .filter((entry) => entry.isFile() && [".js", ".css"].includes(extname(entry.name)))
    .map((entry) => join(entry.parentPath, entry.name))
    .filter((file) => !file.startsWith(vendor));

files.push(join(root, "board.js"));

for (const file of files.sort()) {
    const source = await readFile(file, "utf8");

    const { code, warnings } = await esbuild.transform(source, {
        loader: extname(file).slice(1),
        sourcefile: relative(root, file),
        minify: true,
        target: "esnext",
        charset: "utf8",
        logLevel: "warning",
    });

    // a stylesheet esbuild does not fully understand is a stylesheet it may change
    if (warnings.length) {
        console.error(`minify_site: ${warnings.length} warnings in ${relative(root, file)}`);
        process.exit(1);
    }

    await writeFile(file, code);

    console.log(`minify_site: ${relative(root, file)} ${(source.length / 1024).toFixed(0)} KB as ${(code.length / 1024).toFixed(0)} KB`);
}
