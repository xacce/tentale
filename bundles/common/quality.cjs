const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { createRequire } = require("node:module");
const path = require("node:path");

const profiles = {
  rust: {
    functions: ["function_item", "closure_expression"],
    blocks: ["block"],
    decisions: ["if_expression", "for_expression", "while_expression", "match_arm"],
  },
  csharp: {
    functions: ["method_declaration", "constructor_declaration", "local_function_statement", "lambda_expression"],
    blocks: ["block"],
    decisions: ["if_statement", "while_statement", "do_statement", "for_statement", "foreach_statement",
      "conditional_expression", "catch_clause", "switch_section", "switch_expression_arm"],
  },
  slang: {
    functions: ["function_definition"],
    blocks: ["compound_statement"],
    decisions: ["if_statement", "for_statement", "while_statement", "do_statement", "case_statement",
      "conditional_expression"],
  },
};

function* nodes(root, stopAt = []) {
  const pending = [root];
  while (pending.length) {
    const node = pending.pop();
    if (node !== root && stopAt.includes(node.kind())) continue;
    yield node;
    for (let index = node.namedChildCount() - 1; index >= 0; index--) {
      pending.push(node.namedChild(index));
    }
  }
}

function position(file, node) {
  return {
    file,
    line: node.startPosition().row + 1,
    column: node.startPosition().column + 1,
    end_line: node.endPosition().row + 1,
  };
}

function warning(rule, message, location, related) {
  return { rule, severity: "warning", message, location, ...(related?.length ? { related } : {}) };
}

function blockHashes(root, profile, file, source, minLines, clones) {
  const hashes = new Map();
  const pending = [[root, null]];
  while (pending.length) {
    const [node, children] = pending.pop();
    const kind = node.kind();
    if (kind.includes("comment")) continue;
    if (!children && node.childCount()) {
      const descendants = Array.from({ length: node.childCount() }, (_, index) => node.child(index));
      pending.push([node, descendants]);
      for (const child of descendants) pending.push([child, null]);
      continue;
    }
    const hash = createHash("sha256").update(kind).update("\0");
    if (children) {
      for (const child of children) {
        const digest = hashes.get(child);
        if (digest) hash.update(digest);
        hashes.delete(child);
      }
    } else {
      hash.update(source.subarray(node.startByte(), node.endByte()));
    }
    const digest = hash.digest();
    hashes.set(node, digest);
    if (profile.blocks.includes(kind)
        && children?.filter(child => child.isNamed() && !child.kind().includes("comment")).length >= 2
        && node.endPosition().row - node.startPosition().row - 1 >= minLines) {
      const key = digest.toString("hex");
      if (!clones.has(key)) clones.set(key, []);
      clones.get(key).push(position(file, node));
    }
  }
}

function checkComplexity(node, profile, file, ceiling, findings) {
  const branches = [];
  for (const child of nodes(node, profile.functions)) {
    const kind = child.kind();
    const operator = kind === "binary_expression" && child.childByFieldName("operator")?.kind();
    if (profile.decisions.includes(kind) || operator === "&&" || operator === "||") {
      branches.push(position(file, child));
    }
  }
  const score = 1 + branches.length;
  if (score > ceiling) {
    findings.push(warning("complexity", `Cyclomatic complexity ${score} exceeds ${ceiling}`,
      position(file, node), branches));
  }
}

function integerSetting(settings, name, fallback) {
  const value = settings[name] ?? fallback;
  if (!Number.isInteger(value) || value < 1) throw new Error(`${name} must be a positive integer`);
  return value;
}

function main() {
  const data = process.argv[2];
  const localRequire = createRequire(path.join(data, "package.json"));
  const language = process.argv[3];
  const profile = profiles[language];
  const { packWithConfig } = localRequire("@xberg-io/tree-sitter-language-pack");
  const pack = packWithConfig({ cacheDir: path.join(data, "parsers") });
  if (!pack.hasParser(language)) throw new Error("Missing parser, run bundle-sync");
  const parser = pack.parser(language);

  const { root, files, settings } = JSON.parse(fs.readFileSync(0, "utf8"));
  const maxComplexity = integerSetting(settings, "max_complexity", 10);
  const minLines = integerSetting(settings, "min_clone_lines", 4);
  const rules = (settings.rules ?? []).map(rule => ({
    ...rule,
    name: new RegExp(rule.name_pattern, "u"),
    allowed: new RegExp(rule.allowed_path_pattern, "u"),
  }));
  const findings = [];
  const clones = new Map();
  for (const file of files) {
    const source = fs.readFileSync(path.join(root, file));
    const tree = parser.parseBytes(source);
    if (!tree) throw new Error(`Parser did not return a tree for ${file}`);
    const syntax = tree.rootNode();
    if (syntax.hasError()) {
      const fault = [...nodes(syntax)].find(node => node.isError() || node.isMissing());
      findings.push(warning("syntax", "Parser could not read this source file",
        position(file, fault ?? syntax)));
      continue;
    }
    for (const node of nodes(syntax)) {
      if (!profile.functions.includes(node.kind())) continue;
      if (settings.metrics !== false) checkComplexity(node, profile, file, maxComplexity, findings);
      const name = node.childByFieldName("name")
        ?? node.childByFieldName("declarator")?.childByFieldName("declarator");
      if (!name) continue;
      const nameText = source.subarray(name.startByte(), name.endByte()).toString("utf8");
      for (const rule of rules) {
        if (rule.name.test(nameText) && !rule.allowed.test(file)) {
          findings.push(warning(rule.id, rule.message, position(file, node)));
        }
      }
    }
    if (settings.metrics !== false) blockHashes(syntax, profile, file, source, minLines, clones);
  }
  for (const locations of clones.values()) {
    if (locations.length < 2) continue;
    const [first, ...rest] = locations;
    findings.push(warning("duplicate-block", `Same code block appears ${locations.length} times`, first, rest));
  }
  process.stdout.write(JSON.stringify({ protocol: 1, findings }));
}

main();
