"use strict";

const SUGGESTIONS = [
  "Qui sont les parties ?",
  "Quels montants sont prévus ?",
  "Quels sont les délais à respecter ?",
  "Quelles sont les conditions de résiliation ?",
];
const LAW_SUGGESTIONS = {
  maroc: ["Quelle est la durée de la période d'essai d'un CDI ?", "Quel est le délai pour faire appel d'un jugement ?", "Que dit l'article 230 du DOC ?", "À qui la garde de l'enfant est-elle confiée ?"],
  france: ["Quel est le préavis du locataire en location vide ?", "Que dit l'article 1103 du Code civil ?", "Quel est le délai de rétractation pour un achat à distance ?", "Quelle est la durée de la période d'essai d'un CDI ?"],
};
const SHOWN = 3; // articles affichés en entier
const STORE = "assistant-avocat";
const HEADERS = { "X-Assistant": "1" };

const $ = (id) => document.getElementById(id);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};
const button = (className, text, action) => {
  const node = el("button", className, text);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
};
const typo = (text) => text.replace(/ ([?!:;»])/g, "\u00a0$1").replace(/« /g, "«\u00a0");

let dossiers = [];
let laws = [];           // textes de loi, par pays
let current = null;      // dossier ou textes de loi affichés (current.law = pays)
let messages = [];       // discussion du dossier affiché
let running = null;      // AbortController de la réponse en cours
let openedSource = null; // bouton du passage ouvert

/* ---------- Discussions, gardées dans le navigateur et effacées avec le dossier ---------- */
const storeKey = (id) => `${STORE}:${id}`;
function loadMessages(id) {
  try { const data = JSON.parse(localStorage.getItem(storeKey(id))); return Array.isArray(data) ? data : []; } catch { return []; }
}
function saveMessages(id, list) {
  try { localStorage.setItem(storeKey(id), JSON.stringify(list.slice(-60))); } catch { /* stockage plein ou bloqué */ }
}
function forget(id) { try { localStorage.removeItem(storeKey(id)); } catch { /* stockage bloqué */ } }

/* ---------- Échanges avec le serveur ---------- */
async function api(path, options = {}) {
  let response;
  try { response = await fetch(path, { ...options, headers: { ...HEADERS, ...options.headers } }); }
  catch { throw new Error("L'assistant est arrêté. Relancez-le avec « Lancer Assistant »."); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Une erreur est survenue. Réessayez.");
  return data;
}
let toastTimer = 0;
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 7000);
}

/* ---------- Mise en forme de la réponse (sans jamais injecter de HTML) ---------- */
function inline(parent, text) {
  for (const part of text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
    if (/^`.+`$/.test(part)) parent.append(el("code", "", part.slice(1, -1)));
    else if (/^\*\*.+\*\*$/.test(part)) parent.append(el("strong", "", part.slice(2, -2)));
    else if (part) parent.append(part);
  }
}
async function copy(button, text) {
  const label = button.dataset.label || (button.dataset.label = button.textContent);
  try { await navigator.clipboard.writeText(text); button.textContent = "Copié"; }
  catch { button.textContent = "Copie impossible"; }
  setTimeout(() => { button.textContent = label; }, 1600);
}
function codeBlock(language, code) {
  const box = el("div", "code");
  const head = el("div", "code-head");
  const names = { python: "Python", py: "Python", bash: "Terminal", sh: "Terminal", shell: "Terminal" };
  const button = el("button", "", "Copier le code");
  button.type = "button";
  button.addEventListener("click", () => copy(button, code));
  head.append(el("span", "", names[language.toLowerCase()] || language || "Extrait"), button);
  const pre = el("pre");
  pre.append(el("code", "", code));
  box.append(head, pre);
  return box;
}
function prose(target, text) {
  let list = null, paragraph = null;
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const item = line.match(/^\s*(?:([-*•])|\d+[.)])\s+(.*)/);
    const heading = line.match(/^#{1,4}\s+(.*)/);
    if (item) {
      const tag = item[1] ? "ul" : "ol";
      if (!list || list.localName !== tag) { list = el(tag); target.append(list); }
      const li = el("li"); inline(li, item[2]); list.append(li); paragraph = null;
    } else if (heading) {
      const h = el("h3"); inline(h, heading[1]); target.append(h); list = paragraph = null;
    } else if (!line.trim()) {
      paragraph = null;
    } else {
      if (!paragraph) { paragraph = el("p"); target.append(paragraph); } else paragraph.append(" ");
      inline(paragraph, line.trim()); list = null;
    }
  }
}
function format(target, text) {
  target.replaceChildren();
  // Un bloc non fermé (réponse en cours) va jusqu'à la fin du texte
  const fence = /^[ \t]*```([\w+-]*)[^\n]*\n([\s\S]*?)(?:^[ \t]*```[ \t]*$|(?![\s\S]))/gm;
  let last = 0, match;
  while ((match = fence.exec(text))) {
    prose(target, text.slice(last, match.index));
    target.append(codeBlock(match[1], match[2].replace(/\s+$/, "")));
    last = fence.lastIndex;
  }
  prose(target, text.slice(last));
}

/* Les lignes d'un PDF sont coupées au milieu des phrases : on les recolle, sauf aux titres et aux listes */
function formatPassage(target, source) {
  target.replaceChildren();
  if (source.scanned) target.append(el("p", "unverified", "Texte lu sur un scan : comparez les chiffres et les noms avec l'original."));
  let paragraph = null;
  for (const line of source.text.split("\n")) {
    if (!line.trim()) continue;
    if (line === source.section) { target.append(el("h3", "", line)); paragraph = null; continue; }
    const newParagraph = /^([-•–«]|\d+[.)°]|[a-z]\))\s?/.test(line) || (source.version && /[.;:]$/.test(paragraph?.textContent || "") && /^[A-ZÀ-Ý]/.test(line));
    if (paragraph && (source.ext === ".pdf" || source.scanned) && !source.id && !newParagraph) paragraph.append(" " + line);
    else { paragraph = el("p", "", line); target.append(paragraph); }
  }
}

/* ---------- Dossiers ---------- */
function renderDossiers() {
  const nav = $("dossiers");
  nav.replaceChildren();
  if (!dossiers.length) nav.append(el("p", "", "Aucun dossier pour l'instant."));
  for (const dossier of dossiers) {
    const active = dossier.id === current?.id;
    const node = button("dossier-item" + (active ? " active" : ""), "", () => { toggleMenu(false); openDossier(dossier.id); });
    if (active) node.setAttribute("aria-current", "true");
    const n = dossier.documents.length;
    node.append(el("strong", "", dossier.name), el("span", "", n === 0 ? "Aucun document" : n === 1 ? "1 document" : `${n} documents`));
    nav.append(node);
  }
  renderLaws();
}
function renderLaws() {
  const nav = $("laws");
  nav.hidden = !laws.some((law) => law.codes.length);
  nav.replaceChildren(el("h2", "", "Textes de loi"));
  for (const law of laws) {
    const active = current?.law === law.id;
    const node = button("dossier-item" + (active ? " active" : ""), "", () => { toggleMenu(false); openLaw(law.id); });
    if (active) node.setAttribute("aria-current", "true");
    node.disabled = !law.codes.length;
    node.append(el("strong", "", law.name), el("span", "", law.codes.length ? `${law.codes.length} textes` : "Pas encore installé"));
    nav.append(node);
  }
}
function openLaw(country) {
  const law = laws.find((l) => l.id === country);
  if (!law?.codes.length) return;
  stop();
  closeSource();
  current = { id: `loi-${law.id}`, law: law.id, name: law.name, source: law.source, codes: law.codes, documents: [] };
  messages = loadMessages(current.id);
  try { localStorage.setItem(STORE + "-last", current.id); } catch { /* stockage bloqué */ }
  renderAll();
  $("question").focus({ preventScroll: true });
}
async function openDossier(id) {
  stop();
  closeSource();
  try { current = id ? await api(`/api/dossiers/${id}`) : null; }
  catch (error) { toast(error.message); current = null; }
  messages = current ? loadMessages(current.id) : [];
  try { if (current) localStorage.setItem(STORE + "-last", current.id); } catch { /* stockage bloqué */ }
  renderAll();
  if (current) $("question").focus({ preventScroll: true });
}
async function refresh() {
  dossiers = (await api("/api/dossiers")).dossiers;
  if (current && !current.law) current = dossiers.find((d) => d.id === current.id) || null;
}
async function createDossier(event) {
  event.preventDefault();
  const field = event.target.elements.name;
  if (!field.value.trim()) return field.focus();
  try {
    const dossier = await api("/api/dossiers", { method: "POST", body: JSON.stringify({ name: field.value }) });
    field.value = "";
    toggleMenu(false);
    await refresh();
    await openDossier(dossier.id);
  } catch (error) { toast(error.message); }
}
async function deleteDossier() {
  if (!confirm(`Supprimer le dossier « ${current.name} » ?\n\nSes documents importés et sa discussion seront effacés de l'assistant. Vos fichiers d'origine ne sont pas touchés.`)) return;
  const id = current.id;
  stop();
  try { await api(`/api/dossiers/${id}`, { method: "DELETE" }); } catch (error) { return toast(error.message); }
  forget(id);
  current = null;
  await refresh();
  openDossier(dossiers[0]?.id);
}

/* ---------- Documents ---------- */
const readyDocuments = () => current?.law ? current.codes : current?.documents.filter((d) => d.status === "ready") || [];
const number = (n) => n.toLocaleString("fr-FR");
/* Lien vers le texte officiel : PDF du ministère pour le Maroc, Légifrance pour la France */
function lawUrl(country, code, page, id) {
  if (country === "france") return id ? `https://www.legifrance.gouv.fr/codes/article_lc/${id}` : null;
  return `/api/lois/${country}/pdf?code=${encodeURIComponent(code)}${page ? `#page=${page}` : ""}`;
}
const lawDate = (version) => /^\d{4}-/.test(version) ? new Date(version + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }) : version;
const fileUrl = (id, page) => `/api/dossiers/${current.id}/documents/${id}${page ? `#page=${page}` : ""}`;

function renderDocuments() {
  const list = $("documents");
  list.replaceChildren();
  $("side-title").textContent = current?.law ? "Textes disponibles" : "Documents";
  $("add").hidden = Boolean(current?.law);
  $("side-note").textContent = current?.law
    ? `Source : ${current.source}. Vérifiez qu'un article n'a pas changé depuis la date indiquée.`
    : "PDF, Word, texte, scan ou photo. Vous pouvez aussi les glisser sur la page.";
  for (const code of current?.codes || []) {
    const item = el("li", "document"), text = el("div"), url = lawUrl(current.law, code.code);
    const name = el(url ? "a" : "strong", "", code.code);
    if (url) { name.href = url; name.target = "_blank"; name.rel = "noopener"; }
    text.append(name, el("span", "", `Version du ${lawDate(code.version)}`), el("span", "", `${number(code.articles)} articles`));
    item.append(text);
    list.append(item);
  }
  for (const doc of current?.documents || []) {
    const item = el("li", `document ${doc.status}`);
    const link = el("a", "", doc.name);
    link.href = fileUrl(doc.id);
    link.target = "_blank";
    link.rel = "noopener";
    const state = {
      processing: "Lecture en cours…",
      error: doc.message,
      ready: doc.pages ? `${doc.pages} page${doc.pages > 1 ? "s" : ""}` : "Prêt",
    }[doc.status];
    const text = el("div");
    text.append(link, el("span", "", state));
    if (doc.status === "ready" && doc.message) text.append(el("span", "warning", doc.message));
    const remove = button("remove", "×", async () => {
      if (!confirm(`Retirer « ${doc.name} » du dossier ?`)) return;
      try { await api(`/api/dossiers/${current.id}/documents/${doc.id}`, { method: "DELETE" }); await refresh(); renderSide(); }
      catch (error) { toast(error.message); }
    });
    remove.setAttribute("aria-label", `Retirer ${doc.name}`);
    item.append(text, remove);
    list.append(item);
  }
}
let pollTimer = 0;
function poll() {
  clearTimeout(pollTimer);
  if (!current?.documents.some((d) => d.status === "processing")) return;
  pollTimer = setTimeout(async () => {
    try { await refresh(); renderSide(); } catch { /* le bandeau d'état prévient déjà */ }
    poll();
  }, 1000);
}
async function upload(files) {
  if (!current || current.law) return;
  const id = current.id;
  for (const file of files) {
    try {
      if (file.size > 50 * 1024 * 1024) throw new Error("Ce fichier dépasse 50 Mo.");
      await api(`/api/dossiers/${id}/documents?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    } catch (error) { toast(`${file.name} : ${error.message}`); }
    try { await refresh(); renderSide(); } catch { /* idem */ }
  }
  poll();
}
/* Met à jour les listes sans redessiner la discussion */
function renderSide() {
  renderDossiers();
  renderDocuments();
  renderWelcome();
  updateSend();
}

/* ---------- Discussion ---------- */
function renderAll() {
  document.body.classList.toggle("no-dossier", !current);
  $("start").hidden = Boolean(current);
  $("title").textContent = current ? current.name : "Bienvenue";
  $("delete-dossier").hidden = !current || Boolean(current.law);
  $("show-documents").hidden = !current;
  $("show-documents").textContent = current?.law ? "Textes" : "Documents";
  $("hint").textContent = current?.law
    ? "Texte exact des articles, dans la version indiquée. Aide à la recherche, pas un avis juridique."
    : "Aide à la recherche, pas un avis juridique. Des erreurs sont possibles : vérifiez toujours le passage original.";
  $("composer-wrap").hidden = !current;
  $("side").hidden = !current;
  $("thread").replaceChildren();
  for (const message of messages) renderReply(addExchange(message.question).box, message);
  renderSide();
  $("scroll").scrollTop = messages.length ? $("scroll").scrollHeight : 0;
  poll();
}
function renderWelcome() {
  const ready = readyDocuments().length > 0;
  $("welcome").hidden = !current || messages.length > 0;
  $("clear-chat").hidden = !current || !messages.length;
  $("welcome-title").textContent = ready ? "Que cherchez-vous dans ce dossier\u00a0?" : "Ajoutez les documents de ce dossier";
  $("welcome-text").textContent = ready
    ? "Posez une question précise. Chaque réponse indique le document et la page, pour que vous puissiez vérifier."
    : "Contrats, courriers, jugements : ajoutez-les, puis posez vos questions. Formats acceptés : PDF (même scanné), Word (.docx), texte et photo.";
  if (current?.law) {
    $("welcome-title").textContent = `Que cherchez-vous en ${current.name.toLowerCase()}\u00a0?`;
    $("welcome-text").textContent = "Posez une question ou donnez un numéro d'article. Vous obtenez le texte exact de la loi, sans résumé.";
  }
  $("suggestions").replaceChildren(...(LAW_SUGGESTIONS[current?.law] || SUGGESTIONS).map((question) => button("", typo(question), () => ask(question))));
  $("suggestions").hidden = !ready;
  $("welcome-add").hidden = ready;
}
function addExchange(question) {
  const article = el("article", "exchange");
  const box = el("div");
  article.append(el("h2", "asked", typo(question)), box);
  $("thread").append(article);
  return { article, box };
}
/* Affiche les articles mot pour mot */
function renderArticles(reply, message) {
  for (const source of message.sources.slice(0, SHOWN)) {
    const card = el("article", "article"), body = el("div");
    formatPassage(body, source);
    const more = button("more", "Voir la source", () => openSource(more, source));
    more.setAttribute("aria-expanded", "false");
    card.append(el("h3", "", `${source.section}, ${source.document}`), el("p", "place", [source.context, `version du ${lawDate(source.version)}`].filter(Boolean).join(" · ")), body, more);
    reply.append(card);
  }
}
function renderReply(box, message) {
  box.replaceChildren();
  const reply = el("div", "reply");
  box.append(reply);
  if (message.error) { reply.append(el("p", "failed", message.error)); return; }
  if (message.found === false) {
    const note = el("div", "not-found");
    note.append(el("p", "", message.answer), el("p", "", current?.law ? "Ce sujet relève peut-être d'une loi qui n'est pas dans la liste. Vous pouvez aussi reformuler avec les mots de la loi." : "Reformulez avec les mots du document, ou vérifiez que le bon document est ajouté."));
    reply.append(note);
  } else if (current?.law && message.sources?.length) {
    renderArticles(reply, message);
  } else {
    if (message.judgement) reply.append(el("p", "judgement", "Cette question demande une appréciation juridique. Voici les phrases des documents les plus proches, sans conclusion :"));
    const body = el("div");
    format(body, message.answer);
    reply.append(body);
    if (message.stopped) reply.append(el("p", "stopped", "Réponse interrompue."));
    if (message.unverified?.length) reply.append(el("p", "unverified", `À vérifier : ${message.unverified.join(", ")} n'apparaît pas tel quel dans les passages consultés.`));
  }
  const listed = (message.sources || []).slice(current?.law && message.found !== false ? SHOWN : 0);
  if (listed.length) {
    const section = el("section", "sources");
    const list = el("ul");
    for (const source of listed) {
      const node = button("", "", () => openSource(node, source));
      node.setAttribute("aria-expanded", "false");
      node.append(el("strong", "", source.section || `${source.text.replace(/\s+/g, " ").slice(0, 60)}…`), el("span", "", [source.document, source.location].filter(Boolean).join(", ")));
      const li = el("li"); li.append(node); list.append(li);
    }
    section.append(el("h3", "", current?.law ? "Autres articles proches" : message.found === false ? "Passages les plus proches" : "Passages consultés"), list);
    box.append(section);
  }
  if (message.answer && message.found !== false) {
    const actions = el("div", "actions");
    const node = button("", "Copier la réponse", () => copy(node, message.answer.replace(/\*\*/g, "")));
    actions.append(node);
    box.append(actions);
  }
}

/* ---------- Passage d'un document ---------- */
function openSource(node, source) {
  const same = openedSource === node;
  closeSource();
  if (same) return;
  openedSource = node;
  node.setAttribute("aria-expanded", "true");
  $("panel-title").textContent = source.document;
  $("panel-place").textContent = source.location ? source.location[0].toUpperCase() + source.location.slice(1) : "";
  formatPassage($("panel-text"), source);
  if (current.law) $("panel-place").textContent = [source.section, `version du ${lawDate(source.version)}`, source.location].filter(Boolean).join(", ");
  const exists = Boolean(current.law) || current.documents.some((d) => d.id === source.document_id);
  $("panel-open").hidden = !exists;
  $("panel-open").href = current.law ? lawUrl(current.law, source.document, source.page, source.id) : fileUrl(source.document_id, source.page);
  $("panel-open").textContent = current.law === "france" ? "Voir l'article sur Légifrance" : source.ext === ".docx" ? "Télécharger le document Word" : source.page ? `Ouvrir le document à la page ${source.page}` : "Ouvrir le document";
  $("panel").hidden = false;
  document.body.classList.add("reading");
  $("panel-text").scrollTop = 0;
  $("panel-close").focus({ preventScroll: true });
}
function closeSource() {
  $("panel").hidden = true;
  document.body.classList.remove("reading");
  if (!openedSource) return;
  openedSource.setAttribute("aria-expanded", "false");
  if (openedSource.isConnected) openedSource.focus({ preventScroll: true });
  openedSource = null;
}

/* ---------- Question et réponse ---------- */
function stop() { running?.abort(); }
function updateSend() {
  const ready = readyDocuments().length > 0;
  $("send").classList.toggle("busy", Boolean(running));
  $("send").setAttribute("aria-label", running ? "Arrêter la réponse" : "Envoyer la question");
  $("send").disabled = !running && (!ready || !$("question").value.trim());
  $("question").placeholder = current?.law ? `Posez une question en ${current.name.toLowerCase()}` : ready ? "Posez une question sur ce dossier" : "Ajoutez d'abord un document";
  $("thread").setAttribute("aria-busy", String(Boolean(running)));
}
async function ask(question) {
  if (running || !question || !readyDocuments().length) return;
  const dossierId = current.id, law = current.law, list = messages;
  const message = { question, answer: "" };
  list.push(message);
  renderWelcome();
  closeSource();

  const controller = running = new AbortController();
  updateSend();
  const { article, box } = addExchange(question);
  box.append(el("p", "thinking", law ? "Recherche dans les textes de loi…" : "Recherche dans le dossier…"));
  article.scrollIntoView({ block: "start" });

  let reply = null, frame = 0, finished = false;
  const draw = () => {
    frame = 0;
    if (finished) return;
    if (!reply) { reply = el("div", "reply"); box.replaceChildren(reply); }
    const zone = $("scroll");
    const nearBottom = zone.scrollHeight - zone.scrollTop - zone.clientHeight < 90;
    format(reply, message.answer);
    if (nearBottom) zone.scrollTop = zone.scrollHeight;
  };
  const handle = (line) => {
    if (!line.trim()) return;
    const data = JSON.parse(line);
    if (data.type === "text") { message.answer += data.text; frame ||= requestAnimationFrame(draw); }
    else if (data.type === "done") {
      Object.assign(message, { answer: data.text, found: data.found, sources: data.sources, unverified: data.unverified, judgement: data.judgement });
      finished = true;
    } else if (data.type === "error") { message.error = data.text; finished = true; }
  };
  try {
    const response = await fetch(law ? `/api/lois/${law}/ask` : `/api/dossiers/${dossierId}/ask`, {
      method: "POST", headers: HEADERS, body: JSON.stringify({ question }), signal: controller.signal,
    });
    if (!response.ok) { message.error = (await response.json()).error; finished = true; }
    else {
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const lines = (buffer + value).split("\n");
        buffer = lines.pop();
        lines.forEach(handle);
      }
      handle(buffer);
      if (!finished) throw new Error();
    }
  } catch {
    if (controller.signal.aborted) message.stopped = true;
    else if (!finished) message.error = "La connexion avec l'assistant est perdue. Vérifiez que sa fenêtre est toujours ouverte, puis réessayez.";
  }
  finished = true;
  cancelAnimationFrame(frame);
  if (law || dossiers.some((d) => d.id === dossierId)) saveMessages(dossierId, list);
  if (box.isConnected) renderReply(box, message);
  if (running === controller) running = null;
  updateSend();
}

/* ---------- État de l'assistant ---------- */
let statusTimer = 0;
async function checkStatus() {
  clearTimeout(statusTimer);
  let status = "error", text = "L'assistant est arrêté. Relancez-le avec « Lancer Assistant ».";
  try {
    status = (await api("/api/status")).status;
    text = "L'assistant n'a pas pu démarrer. Vérifiez qu'Ollama est installé, puis réessayez.";
  } catch { /* serveur fermé */ }
  $("status").className = `status ${status}`;
  $("status-text").textContent = { ready: "Prêt", starting: "Préparation…", error: "Indisponible" }[status];
  $("notice").hidden = status !== "error";
  $("notice-text").textContent = text;
  statusTimer = setTimeout(checkStatus, status === "ready" ? 20000 : 1500);
}

/* ---------- Menus, thème, événements ---------- */
function toggleMenu(open) {
  $("sidebar").classList.toggle("open", open);
  $("side").classList.remove("open");
  $("scrim").hidden = !open;
  $("menu").setAttribute("aria-expanded", String(open));
}
function toggleDocuments(open) {
  $("sidebar").classList.remove("open");
  $("side").classList.toggle("open", open);
  $("scrim").hidden = !open;
  $("show-documents").setAttribute("aria-expanded", String(open));
}
const closeMenus = () => { toggleMenu(false); $("show-documents").setAttribute("aria-expanded", "false"); };
function setTheme(theme) { document.documentElement.dataset.theme = theme; }
function savedTheme() { try { return localStorage.getItem(STORE + "-theme"); } catch { return null; } }
setTheme(savedTheme() || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("theme").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  setTheme(theme);
  try { localStorage.setItem(STORE + "-theme", theme); } catch { /* stockage bloqué */ }
});

const input = $("question");
function resize() { input.style.height = "auto"; input.style.height = `${input.scrollHeight}px`; }
function submit() {
  const question = input.value.trim();
  if (running || !question || !readyDocuments().length) return;
  input.value = "";
  resize();
  ask(question);
}
input.addEventListener("input", () => { resize(); updateSend(); });
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); }
});
$("composer").addEventListener("submit", (event) => { event.preventDefault(); if (running) stop(); else submit(); });
for (const id of ["new-dossier", "start-form"]) $(id).addEventListener("submit", createDossier);
$("delete-dossier").addEventListener("click", deleteDossier);
$("clear-chat").addEventListener("click", () => {
  if (!confirm(current.law ? "Effacer toute la discussion sur ces textes de loi ?" : "Effacer toute la discussion de ce dossier ? Les documents sont gardés.")) return;
  stop();
  forget(current.id);
  messages = [];
  closeSource();
  renderAll();
});
const picker = $("file");
picker.addEventListener("change", () => { upload([...picker.files]); picker.value = ""; });
for (const id of ["add", "welcome-add"]) $(id).addEventListener("click", () => picker.click());
$("menu").addEventListener("click", () => toggleMenu(!$("sidebar").classList.contains("open")));
$("show-documents").addEventListener("click", () => toggleDocuments(!$("side").classList.contains("open")));
$("scrim").addEventListener("click", closeMenus);
$("panel-close").addEventListener("click", closeSource);
$("retry").addEventListener("click", async () => { try { await api("/api/retry", { method: "POST", body: "{}" }); } catch { /* serveur fermé */ } checkStatus(); });
document.addEventListener("keydown", (event) => { if (event.key === "Escape") { closeSource(); closeMenus(); } });

/* Glisser-déposer sur toute la page */
let depth = 0;
const hasFiles = (event) => current && !current.law && [...(event.dataTransfer?.types || [])].includes("Files");
const showDrop = (on) => { $("drop").hidden = !on; if (!on) depth = 0; };
document.addEventListener("dragenter", (event) => { if (hasFiles(event)) { depth++; showDrop(true); } });
document.addEventListener("dragleave", () => { if (depth && --depth === 0) showDrop(false); });
document.addEventListener("dragover", (event) => event.preventDefault());
document.addEventListener("drop", (event) => { event.preventDefault(); if (hasFiles(event)) upload([...event.dataTransfer.files]); showDrop(false); });

(async () => {
  checkStatus();
  let last = null;
  try { last = localStorage.getItem(STORE + "-last"); } catch { /* stockage bloqué */ }
  try { await refresh(); laws = (await api("/api/lois")).lois; } catch (error) { toast(error.message); }
  if (last?.startsWith("loi-") && laws.some((l) => `loi-${l.id}` === last && l.codes.length)) return openLaw(last.slice(4));
  openDossier((dossiers.find((d) => d.id === last) || dossiers[0])?.id);
})();
