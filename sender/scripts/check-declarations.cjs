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
const config = ts.getParsedCommandLineOfConfigFile(
  path.join(senderRoot, "tsconfig.json"),
  { noCheck: false, noEmit: true, skipLibCheck: false },
  {
    ...ts.sys,
    onUnRecoverableConfigFileDiagnostic: (diagnostic) => {
      console.error(ts.formatDiagnostics([diagnostic], formatHost));
      process.exit(1);
    },
  },
);
if (!config) throw new Error("Sender compiler configuration could not be read");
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
