/**
 * Petit convertisseur Markdown -> HTML pour les réponses de l'assistant.
 * Le texte est d'abord échappé : aucun HTML venant du modèle n'est interprété.
 * Gère : titres, gras, italique, code, blocs de code, listes, tableaux, liens http(s).
 */
const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, (c) => ESCAPES[c]);
}

function inline(text) {
    return text
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
        .replace(
            /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
            '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
        );
}

function isTableSeparator(line) {
    return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line);
}

function splitRow(line) {
    return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

export function renderMarkdown(source) {
    const lines = escapeHtml(source || "").split(/\r?\n/);
    const out = [];
    let i = 0;
    while (i < lines.length) {
        const line = lines[i];
        // Bloc de code
        if (/^```/.test(line)) {
            const code = [];
            i++;
            while (i < lines.length && !/^```/.test(lines[i])) {
                code.push(lines[i]);
                i++;
            }
            i++;
            out.push(`<pre><code>${code.join("\n")}</code></pre>`);
            continue;
        }
        // Tableau
        if (line.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
            const head = splitRow(line);
            i += 2;
            const rows = [];
            while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
                rows.push(splitRow(lines[i]));
                i++;
            }
            out.push(
                '<table class="table table-sm table-bordered o_safeloop_table"><thead><tr>' +
                    head.map((c) => `<th>${inline(c)}</th>`).join("") +
                    "</tr></thead><tbody>" +
                    rows
                        .map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>")
                        .join("") +
                    "</tbody></table>"
            );
            continue;
        }
        // Titres
        const heading = line.match(/^(#{1,4})\s+(.*)$/);
        if (heading) {
            const level = Math.min(heading[1].length + 3, 6);
            out.push(`<h${level}>${inline(heading[2])}</h${level}>`);
            i++;
            continue;
        }
        // Listes
        if (/^\s*([-*]|\d+[.)])\s+/.test(line)) {
            const ordered = /^\s*\d+[.)]\s+/.test(line);
            const items = [];
            while (i < lines.length && /^\s*([-*]|\d+[.)])\s+/.test(lines[i])) {
                items.push(lines[i].replace(/^\s*([-*]|\d+[.)])\s+/, ""));
                i++;
            }
            const tag = ordered ? "ol" : "ul";
            out.push(`<${tag}>` + items.map((it) => `<li>${inline(it)}</li>`).join("") + `</${tag}>`);
            continue;
        }
        // Ligne vide
        if (!line.trim()) {
            i++;
            continue;
        }
        // Paragraphe
        const para = [];
        while (
            i < lines.length &&
            lines[i].trim() &&
            !/^```/.test(lines[i]) &&
            !/^#{1,4}\s/.test(lines[i]) &&
            !/^\s*([-*]|\d+[.)])\s+/.test(lines[i]) &&
            !(lines[i].includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
        ) {
            para.push(inline(lines[i]));
            i++;
        }
        out.push(`<p>${para.join("<br/>")}</p>`);
    }
    return out.join("");
}
