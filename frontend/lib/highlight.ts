import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import diff from "highlight.js/lib/languages/diff";
import ini from "highlight.js/lib/languages/ini";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import markdownLang from "highlight.js/lib/languages/markdown";
import plaintext from "highlight.js/lib/languages/plaintext";
import python from "highlight.js/lib/languages/python";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";

hljs.registerLanguage("bash", bash);
hljs.registerLanguage("sh", bash);
hljs.registerLanguage("shell", bash);
hljs.registerLanguage("zsh", bash);
hljs.registerLanguage("diff", diff);
hljs.registerLanguage("ini", ini);
hljs.registerLanguage("toml", ini);
hljs.registerLanguage("javascript", javascript);
hljs.registerLanguage("js", javascript);
hljs.registerLanguage("typescript", typescript);
hljs.registerLanguage("ts", typescript);
hljs.registerLanguage("json", json);
hljs.registerLanguage("markdown", markdownLang);
hljs.registerLanguage("md", markdownLang);
hljs.registerLanguage("plaintext", plaintext);
hljs.registerLanguage("text", plaintext);
hljs.registerLanguage("python", python);
hljs.registerLanguage("py", python);
hljs.registerLanguage("sql", sql);
hljs.registerLanguage("html", xml);
hljs.registerLanguage("xml", xml);
hljs.registerLanguage("yaml", yaml);
hljs.registerLanguage("yml", yaml);

export const KNOWN_LANGUAGES = new Set(hljs.listLanguages());

export function languageFromClassName(className: string | undefined): string | null {
  const match = /language-([\w-]+)/.exec(className ?? "");
  return match ? match[1] : null;
}

export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** Returns highlighted HTML (all input is escaped) plus the resolved label. */
export function highlight(code: string, language: string | null): { html: string; label: string } {
  const resolved = language && KNOWN_LANGUAGES.has(language) ? language : null;
  try {
    if (resolved) {
      return {
        html: hljs.highlight(code, { language: resolved, ignoreIllegals: true }).value,
        label: resolved,
      };
    }
    if (code.trim().length === 0) return { html: "", label: language ?? "text" };
    const auto = hljs.highlightAuto(code);
    return { html: auto.value, label: language ?? auto.language ?? "text" };
  } catch {
    return { html: escapeHtml(code), label: language ?? "text" };
  }
}
