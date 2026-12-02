const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

// Expo's dependency declarations conflict with the Node/DOM globals. Check our
// declarations in the full project context, with library skipping disabled,
// while leaving diagnostics owned by dependencies to their maintainers.
const senderRoot = path.resolve(__dirname, "..");
/** @type {import("typescript").FormatDiagnosticsHost} */
const formatHost = {
  getCurrentDirectory: () => senderRoot,
  getCanonicalFileName: (name) => name,
  getNewLine: () => "\n",
};
// The adapter supplies the exact --showConfig output it verified. Never re-read
// inherited options here, since that could relax the declaration program.
if (process.argv[2] !== "--verified-config-stdin") {
  throw new Error("Run typecheck through tools/sender_check.py tsc");
}
const effective = JSON.parse(fs.readFileSync(0, "utf8"));
const config = ts.parseJsonConfigFileContent(
  { compilerOptions: effective.compilerOptions, files: effective.files },
  ts.sys,
  senderRoot,
);
// Request diagnostics for authored declarations despite Expo's dependency skip.
config.options.skipLibCheck = false;
const program = ts.createProgram(config.fileNames, config.options);
const diagnostics = [...config.errors];
for (const source of program.getSourceFiles()) {
  const relative = path.relative(senderRoot, source.fileName);
  if (
    source.isDeclarationFile &&
    !relative.startsWith("..") &&
    !path.isAbsolute(relative) &&
    !relative.split(path.sep).includes("node_modules")
  ) {
    diagnostics.push(...program.getSyntacticDiagnostics(source));
    diagnostics.push(...program.getSemanticDiagnostics(source));
  }
}
if (diagnostics.length) {
  console.error(ts.formatDiagnostics(diagnostics, formatHost));
  process.exitCode = 1;
}
