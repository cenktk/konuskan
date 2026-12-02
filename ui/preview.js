"use strict";
// File preview: escape HTML first, then render a small Markdown subset (headings, lists, checklists,
// tables, code blocks, bold/italic/code). Only tags made here reach innerHTML (DECISIONS 21).
const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1"); // link text only: the preview never navigates
}

function renderMarkdown(src) {
  const lines = esc(src).split("\n"), out = [];
  let i = 0;
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) {
      const code = [];
      for (i++; i < lines.length && !/^```/.test(lines[i]); i++) code.push(lines[i]);
      i++;
      out.push(`<pre><code>${code.join("\n")}</code></pre>`);
    } else if (/^#{1,6}\s/.test(l)) {
      const n = l.match(/^#+/)[0].length;
      out.push(`<h${n}>${inline(l.slice(n).trim())}</h${n}>`);
      i++;
    } else if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || "")) {
      const head = cells(l), rows = [];
      for (i += 2; i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i]); i++) rows.push(cells(lines[i]));
      out.push("<table><thead><tr>" + head.map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>" +
        rows.map((r) => "<tr>" + r.map((c) => `<td>${c}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
    } else if (/^\s*([-*+]|\d+[.)])\s/.test(l)) {
      const ordered = /^\s*\d/.test(l), items = [];
      for (; i < lines.length && /^\s*([-*+]|\d+[.)])\s/.test(lines[i]); i++) {
        const t = lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, "");
        const box = t.match(/^\[([ xX])\]\s*(.*)$/);
        items.push(box
          ? `<li class="check"><input type="checkbox" disabled${box[1] === " " ? "" : " checked"}> ${inline(box[2])}</li>`
          : `<li>${inline(t)}</li>`);
      }
      out.push(`<${ordered ? "ol" : "ul"}>${items.join("")}</${ordered ? "ol" : "ul"}>`);
    } else if (l.trim()) {
      const para = [];
      for (; i < lines.length && lines[i].trim() && !/^(```|#{1,6}\s|\s*([-*+]|\d+[.)])\s|\s*\|)/.test(lines[i]); i++) para.push(inline(lines[i]));
      if (!para.length) { para.push(inline(l)); i++; }
      out.push(`<p>${para.join("<br>")}</p>`);
    } else i++;
  }
  return out.join("\n");
}

// Markdown files render; any other text file shows as escaped plain text
function renderFile(path, text) {
  return /\.(md|markdown|txt)$/i.test(path) || !/\.[^/]+$/.test(path)
    ? renderMarkdown(text) : `<pre><code>${esc(text)}</code></pre>`;
}
