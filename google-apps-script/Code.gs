/**
 * Alertes Marchés — base des abonnés Premium (Google Sheet + Apps Script, gratuit).
 *
 * Ce script, attaché à ton Google Sheet :
 *   1. reçoit les demandes Premium envoyées depuis l'appli et les ajoute au tableau (statut « En attente ») ;
 *   2. t'envoie un e-mail avec deux boutons : ✅ Approuver / ❌ Refuser ;
 *   3. quand tu approuves, passe la ligne en « Actif » et envoie au client un e-mail « accès activé » ;
 *   4. donne chaque matin à GitHub la liste des abonnés actifs (avec un jeton secret) ;
 *   5. peut envoyer les e-mails d'alerte via ton compte Google (pas besoin de serveur SMTP) ;
 *   6. gère les comptes clients (feuille « Comptes ») : connexion sans mot de passe, par code reçu par e-mail.
 *
 * Réglages : Paramètres du projet › Propriétés du script :
 *   ADMIN_EMAIL   ton adresse : reçoit les demandes, et seule adresse autorisée sur la page admin
 *   TOKEN         un long mot de passe aléatoire, le même que le secret GitHub APPS_SCRIPT_TOKEN
 *   DUREE_JOURS   durée d'un abonnement approuvé (ex. 30)
 *   APP_URL       https://djoe555.github.io/alertes-marches/
 */

const FEUILLE = "Abonnés";
const COLS = ["ID", "Demandé le", "Statut", "Canal", "Contact", "Nom de l'alerte", "Filtres", "Fin", "Langue", "Note"];
const P = () => PropertiesService.getScriptProperties();
const prop = (k, d) => P().getProperty(k) || d;

function feuille_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(FEUILLE);
  if (!sh) {
    sh = ss.insertSheet(FEUILLE);
    sh.appendRow(COLS);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, COLS.length).setFontWeight("bold").setBackground("#12325b").setFontColor("#ffffff");
    const regle = SpreadsheetApp.newDataValidation().requireValueInList(["En attente", "Actif", "Refusé", "Terminé"], true).build();
    sh.getRange("C2:C").setDataValidation(regle);
  }
  return sh;
}

const FEUILLE_COMPTES = "Comptes";
const COLS_COMPTES = ["E-mail", "Nom", "Entreprise", "Téléphone", "Langue", "Créé le", "Dernière connexion", "Statut", "Jeton (empreinte)"];

function comptes_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(FEUILLE_COMPTES);
  if (!sh) {
    sh = ss.insertSheet(FEUILLE_COMPTES);
    sh.appendRow(COLS_COMPTES);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, COLS_COMPTES.length).setFontWeight("bold").setBackground("#12325b").setFontColor("#ffffff");
  }
  return sh;
}

function compte_(email) {
  const sh = comptes_();
  const v = sh.getDataRange().getValues();
  for (let i = 1; i < v.length; i++) if (String(v[i][0]).toLowerCase() === email) return { sh, row: i + 1, vals: v[i] };
  return null;
}

const hash_ = s => Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, s + prop("TOKEN", ""))).slice(0, 32);
const emailOk_ = e => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e);

const TXT_CODE = {
  fr: ["Votre code de connexion", c => `Votre code Alertes Marchés : ${c}\nIl est valable 10 minutes.`],
  en: ["Your sign-in code", c => `Your Alertes Marchés code: ${c}\nIt is valid for 10 minutes.`],
  es: ["Su código de acceso", c => `Su código de Alertes Marchés: ${c}\nVálido durante 10 minutos.`],
  ar: ["رمز الدخول", c => `رمز الدخول إلى Alertes Marchés: ${c}\nصالح لمدة 10 دقائق.`],
};

function envoyerCode_(email, langue, destinataire) {
  const cache = CacheService.getScriptCache();
  const essais = Number(cache.get("n2:" + email) || 0);
  if (essais >= 5) return false;  // 5 codes envoyés par heure au plus
  const code = String(Math.floor(100000 + Math.random() * 900000));
  cache.put("c:" + email, hash_(code), 600);
  cache.remove("f:" + email);
  const t = TXT_CODE[langue] || TXT_CODE.fr;
  MailApp.sendEmail({ to: destinataire || email, subject: `${code} – ${t[0]}`, body: t[1](code), name: "Alertes Marchés",
    htmlBody: `<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto"><div style="background:#12325b;color:#fff;padding:16px 20px;border-radius:12px 12px 0 0;font-weight:bold">Alertes Marchés</div><div style="border:1px solid #e3e7ee;border-top:0;padding:24px;border-radius:0 0 12px 12px;text-align:center"><p style="color:#5d6878">${t[0]}</p><div style="font-size:34px;letter-spacing:8px;font-weight:bold;color:#12325b">${code}</div><p style="color:#5d6878;font-size:13px">${t[1]("").split("\n")[1]}</p></div></div>` });
  cache.put("n2:" + email, String(essais + 1), 3600);  // ne compte que les codes réellement envoyés
  return true;
}

function comptesPost_(d) {
  const email = String(d.email || "").trim().toLowerCase().slice(0, 120);
  const langue = ["fr", "en", "es", "ar"].includes(d.langue) ? d.langue : "fr";
  if (!emailOk_(email)) return json_({ ok: false, err: "email" });
  const lock = LockService.getScriptLock(); lock.waitLock(10000);
  try {
    if (d.action === "inscription") {
      const nom = String(d.nom || "").trim().slice(0, 80);
      if (nom.length < 2) return json_({ ok: false, err: "nom" });
      let c = compte_(email);
      if (!c) {
        comptes_().appendRow([email, nom, String(d.entreprise || "").slice(0, 100), String(d.tel || "").replace(/[^\d+ ]/g, "").slice(0, 20), langue, new Date(), "", "Nouveau", ""]);
        if (prop("NOTIF_INSCRIPTION", "1") === "1")
          MailApp.sendEmail({ to: prop("ADMIN_EMAIL", Session.getEffectiveUser().getEmail()), subject: `👤 Nouveau compte – ${nom}`, name: "Alertes Marchés",
            body: `${nom}${d.entreprise ? " (" + d.entreprise + ")" : ""}\n${email}${d.tel ? "\n" + d.tel : ""}` });
      }
      const ok = envoyerCode_(email, langue);
      return json_(ok ? { ok } : { ok, err: "trop" });
    }
    if (d.action === "connexion") {
      const c = compte_(email);
      if (!c) return json_({ ok: false, err: "inconnu" });
      if (c.vals[7] === "Bloqué") return json_({ ok: false, err: "bloque" });
      const ok = envoyerCode_(email, langue);
      return json_(ok ? { ok } : { ok, err: "trop" });
    }
    if (d.action === "verifier") {
      const cache = CacheService.getScriptCache();
      const fautes = Number(cache.get("f:" + email) || 0);
      if (fautes >= 5) return json_({ ok: false, err: "trop" });
      if (cache.get("c:" + email) !== hash_(String(d.code || "").trim())) { cache.put("f:" + email, String(fautes + 1), 600); return json_({ ok: false, err: "code" }); }
      cache.remove("c:" + email);
      const c = compte_(email);
      if (!c) return json_({ ok: false, err: "inconnu" });
      const jeton = Utilities.getUuid() + Utilities.getUuid().slice(0, 8);
      c.sh.getRange(c.row, 7).setValue(new Date());
      if (c.vals[7] === "Nouveau") c.sh.getRange(c.row, 8).setValue("Vérifié");
      c.sh.getRange(c.row, 9).setValue(hash_(jeton));
      return json_({ ok: true, jeton, email, nom: c.vals[1], entreprise: c.vals[2], tel: c.vals[3] });
    }
    if (d.action === "moi") {
      const c = compte_(email);
      if (!c || !d.jeton || c.vals[8] !== hash_(String(d.jeton)) || c.vals[7] === "Bloqué") return json_({ ok: false, err: "session" });
      return json_({ ok: true, email, nom: c.vals[1], entreprise: c.vals[2], tel: c.vals[3], abos: abosDe_(email, c.vals[3]) });
    }
  } finally { lock.releaseLock(); }
  return json_({ ok: false, err: "action" });
}

// abonnements Premium liés à un compte (même e-mail ou même numéro WhatsApp)
function abosDe_(email, tel) {
  const sh = feuille_(), n = sh.getLastRow();
  if (n < 2) return [];
  const t = String(tel || "").replace(/\D/g, "").slice(-9);
  return sh.getRange(2, 1, n - 1, COLS.length).getValues().filter(v => {
    const c = String(v[4]).trim().toLowerCase();
    return c === email || (t.length === 9 && c.replace(/\D/g, "").slice(-9) === t);
  }).map(v => ({ id: String(v[0]), statut: v[2], canal: v[3], nom: v[5], fin: v[7] ? new Date(v[7]).toISOString() : "" }));
}

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

function signe_(id) {
  const sig = Utilities.computeHmacSha256Signature(id, prop("TOKEN", "change-moi"));
  return Utilities.base64EncodeWebSafe(sig).slice(0, 22);
}

function page_(titre, texte, couleur) {
  return HtmlService.createHtmlOutput(
    `<meta name="viewport" content="width=device-width,initial-scale=1"><div style="font-family:Arial,sans-serif;max-width:520px;margin:40px auto;padding:24px;border-radius:14px;border:1px solid #e3e7ee">
     <div style="font-size:42px">${couleur === "ok" ? "✅" : couleur === "non" ? "❌" : "ℹ️"}</div><h2 style="color:#12325b">${titre}</h2><p style="color:#5d6878;font-size:16px">${texte}</p></div>`
  ).setTitle(titre);
}

function trouve_(id) {
  const sh = feuille_();
  const v = sh.getDataRange().getValues();
  for (let i = 1; i < v.length; i++) if (String(v[i][0]) === id) return { sh, row: i + 1, vals: v[i] };
  return null;
}

// ------------------------------------------------------------------ demandes depuis l'appli (POST)
function doPost(e) {
  try { return traiter_(e); }
  catch (err) { console.error(err && err.stack || err); return json_({ ok: false, err: "serveur", detail: String(err && err.message || err) }); }
}

function traiter_(e) {
  let d = {};
  try { d = JSON.parse(e.postData.contents || "{}"); } catch (err) { return json_({ ok: false, err: "json" }); }

  if (d.action === "envoyer") return envoyer_(d);  // utilisé par GitHub Actions
  if (["inscription", "connexion", "verifier", "moi"].includes(d.action)) return comptesPost_(d);
  if (String(d.action || "").startsWith("admin_")) return adminPost_(d);

  if (d.action !== "demande") return json_({ ok: false, err: "action" });
  const canal = d.canal === "whatsapp" ? "whatsapp" : "email";
  let contact = String(d.contact || "").trim().slice(0, 120);
  if (canal === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contact)) return json_({ ok: false, err: "contact" });
  if (canal === "whatsapp") {
    contact = contact.replace(/[^\d+]/g, "");
    if (contact.startsWith("00")) contact = "+" + contact.slice(2);
    if (/^0\d{9}$/.test(contact)) contact = "+212" + contact.slice(1);
    if (contact.replace(/\D/g, "").length < 11) return json_({ ok: false, err: "contact" });
  }
  const nom = String(d.nom || "Mon alerte").replace(/\|/g, "/").slice(0, 120);
  const filtres = String(d.filtres || "").slice(0, 1000);
  const langue = ["fr", "en", "es", "ar"].includes(d.langue) ? d.langue : "fr";

  const lock = LockService.getScriptLock(); lock.waitLock(10000);
  try {
    const sh = feuille_();
    // pas de doublon : même contact + même alerte encore en attente ou actif
    const v = sh.getDataRange().getValues();
    for (let i = 1; i < v.length; i++) {
      if (v[i][4] === contact && v[i][5] === nom && (v[i][2] === "En attente" || v[i][2] === "Actif")) return json_({ ok: true, deja: true });
    }
    const id = Utilities.getUuid().slice(0, 8);
    sh.appendRow([id, new Date(), "En attente", canal, contact, nom, filtres, "", langue, ""]);
    notifieAdmin_(id, canal, contact, nom, filtres);
    return json_({ ok: true });
  } finally { lock.releaseLock(); }
}

function notifieAdmin_(id, canal, contact, nom, filtres) {
  const base = ScriptApp.getService().getUrl();
  const ok = `${base}?action=approuver&id=${id}&s=${signe_(id)}`;
  const non = `${base}?action=refuser&id=${id}&s=${signe_(id)}`;
  const voir = prop("APP_URL", "https://djoe555.github.io/alertes-marches/") + "#" + filtres;
  MailApp.sendEmail({
    to: prop("ADMIN_EMAIL", Session.getEffectiveUser().getEmail()),
    subject: `⭐ Nouvelle demande Premium – ${nom}`,
    name: "Alertes Marchés",
    htmlBody: `<div style="font-family:Arial,sans-serif;max-width:560px">
      <h2 style="color:#12325b">Nouvelle demande Premium</h2>
      <p><b>${nom}</b><br>${canal === "email" ? "✉️ E-mail" : "💬 WhatsApp"} : <b>${contact}</b></p>
      <p><a href="${voir}">Voir les offres de cette alerte</a></p>
      <p><a href="${ok}" style="background:#0f7b4f;color:#fff;padding:12px 20px;text-decoration:none;border-radius:10px;font-weight:bold;display:inline-block">✅ Approuver (${prop("DUREE_JOURS", "30")} jours)</a>
      &nbsp; <a href="${non}" style="background:#c62828;color:#fff;padding:12px 20px;text-decoration:none;border-radius:10px;font-weight:bold;display:inline-block">❌ Refuser</a></p>
      <p style="color:#5d6878;font-size:13px">Tu peux aussi changer le statut directement dans ton Google Sheet.</p></div>`,
  });
}

// ------------------------------------------------------------------ approbation, refus, liste (GET)
function doGet(e) {
  // L'appli envoie ses requêtes en GET (?d=<json>) : plus fiable que POST depuis certains navigateurs.
  if (e.parameter.d) return doPost({ postData: { contents: e.parameter.d } });
  const a = e.parameter.action;
  if (a === "abonnes") {
    if (e.parameter.token !== prop("TOKEN", "")) return json_({ ok: false, err: "token" });
    const v = feuille_().getDataRange().getValues();
    const auj = new Date(); auj.setHours(0, 0, 0, 0);
    const out = [];
    for (let i = 1; i < v.length; i++) {
      const [id, , statut, canal, contact, nom, filtres, fin, langue, note] = v[i];
      if (statut !== "Actif") continue;
      if (fin && new Date(fin) < auj) continue;
      out.push({ id, canal, contact, nom, filtres, fin: fin ? Utilities.formatDate(new Date(fin), "Africa/Casablanca", "yyyy-MM-dd") : "", langue, test: /test/i.test(String(note || "")) });
    }
    return json_({ ok: true, abonnes: out });
  }
  if (a === "approuver" || a === "refuser") {
    const id = String(e.parameter.id || "");
    if (signe_(id) !== e.parameter.s) return page_("Lien invalide", "Ce lien n'est pas valable.", "info");
    const r = decide_(id, a);
    if (!r.ok) return page_(r.titre, r.texte, "info");
    return page_(r.titre, r.texte, a === "approuver" ? "ok" : "non");
  }
  return page_("Alertes Marchés", "Service en ligne.", "info");
}

// Approuver / refuser / prolonger / terminer une ligne du tableau « Abonnés »
function decide_(id, op, jours) {
  const r = trouve_(id);
  if (!r) return { ok: false, titre: "Demande introuvable", texte: "Elle a peut-être été supprimée du tableau." };
  const [, , statut, canal, contact, nom, , finAct, langue] = r.vals;
  const fmt = d => Utilities.formatDate(d, "Africa/Casablanca", "dd/MM/yyyy");
  if (op === "refuser") { r.sh.getRange(r.row, 3).setValue("Refusé"); return { ok: true, titre: "Demande refusée", texte: `${nom} – ${contact}` }; }
  if (op === "terminer") { r.sh.getRange(r.row, 3).setValue("Terminé"); return { ok: true, titre: "Abonnement arrêté", texte: `${nom} – ${contact}` }; }
  if (op === "prolonger") {
    const base = finAct && new Date(finAct) > new Date() ? new Date(finAct) : new Date();
    base.setDate(base.getDate() + Number(jours || prop("DUREE_JOURS", "30")));
    r.sh.getRange(r.row, 8).setValue(base); r.sh.getRange(r.row, 3).setValue("Actif");
    return { ok: true, titre: "Abonnement prolongé", texte: `${nom} – jusqu'au ${fmt(base)}` };
  }
  if (statut === "Actif") return { ok: false, titre: "Déjà actif", texte: `${nom} – ${contact}` };
  const fin = new Date(); fin.setDate(fin.getDate() + Number(jours || prop("DUREE_JOURS", "30")));
  r.sh.getRange(r.row, 3).setValue("Actif");
  r.sh.getRange(r.row, 8).setValue(fin);
  let note = "", wa = "";
  if (canal === "email") { bienvenue_(contact, nom, fin, langue); note = "Le client vient de recevoir un e-mail de confirmation."; }
  else {
    wa = `https://wa.me/${String(contact).replace(/\D/g, "")}?text=${encodeURIComponent(msgBienvenue_(langue, nom, fin).texte)}`;
    note = `Envoie-lui la confirmation : <a href="${wa}">ouvrir WhatsApp</a>`;
  }
  return { ok: true, titre: "Accès activé ✓", texte: `${nom} – ${contact}<br>Jusqu'au ${fmt(fin)}.<br><br>${note}`, wa };
}

// ------------------------------------------------------------------ espace admin (réservé à ADMIN_EMAIL, code à usage unique)
function adminPost_(d) {
  const email = String(d.email || "").trim().toLowerCase();
  const admin = String(prop("ADMIN_EMAIL", "")).trim().toLowerCase();
  const cache = CacheService.getScriptCache();
  if (d.action === "admin_code") {
    if (email && email === admin) envoyerCode_("admin:" + email, "fr", email);
    return json_({ ok: true });  // même réponse pour tout le monde : on ne révèle pas qui est admin
  }
  if (d.action === "admin_verifier") {
    if (email !== admin) return json_({ ok: false, err: "code" });
    const k = "admin:" + email, fautes = Number(cache.get("f:" + k) || 0);
    if (fautes >= 5) return json_({ ok: false, err: "trop" });
    if (cache.get("c:" + k) !== hash_(String(d.code || "").trim())) { cache.put("f:" + k, String(fautes + 1), 600); return json_({ ok: false, err: "code" }); }
    cache.remove("c:" + k);
    const jeton = Utilities.getUuid() + Utilities.getUuid();
    cache.put("adm:" + hash_(jeton), "1", 21600);  // session de 6 h
    return json_({ ok: true, jeton });
  }
  if (!d.jeton || !cache.get("adm:" + hash_(String(d.jeton)))) return json_({ ok: false, err: "session" });
  if (d.action === "admin_liste") {
    const iso = x => x instanceof Date ? x.toISOString() : String(x || "");
    const ab = feuille_().getDataRange().getValues().slice(1).map(r => ({ id: r[0], le: iso(r[1]), statut: r[2], canal: r[3], contact: r[4], nom: r[5], filtres: r[6], fin: iso(r[7]), langue: r[8], note: r[9] }));
    const cp = comptes_().getDataRange().getValues().slice(1).map(r => ({ email: r[0], nom: r[1], entreprise: r[2], tel: r[3], langue: r[4], cree: iso(r[5]), vu: iso(r[6]), statut: r[7] }));
    return json_({ ok: true, abonnes: ab, comptes: cp, quota: MailApp.getRemainingDailyQuota(), duree: Number(prop("DUREE_JOURS", "30")) });
  }
  if (d.action === "admin_action") {
    const lock = LockService.getScriptLock(); lock.waitLock(10000);
    try { return json_(decide_(String(d.id || ""), String(d.op || ""), d.jours)); } finally { lock.releaseLock(); }
  }
  return json_({ ok: false, err: "action" });
}

function msgBienvenue_(langue, nom, fin) {
  const d = Utilities.formatDate(fin, "Africa/Casablanca", "dd/MM/yyyy");
  const app = prop("APP_URL", "https://djoe555.github.io/alertes-marches/");
  const T = {
    fr: ["Votre accès Premium est activé ✅", `Bonjour, votre alerte « ${nom} » est active jusqu'au ${d}. Vous recevrez chaque matin les nouvelles offres et les rappels de date limite. ${app}`],
    en: ["Your Premium access is active ✅", `Hello, your alert “${nom}” is active until ${d}. Every morning you will receive new tenders and deadline reminders. ${app}`],
    es: ["Su acceso Premium está activado ✅", `Hola, su alerta «${nom}» está activa hasta el ${d}. Cada mañana recibirá las nuevas licitaciones y los recordatorios de plazo. ${app}`],
    ar: ["تم تفعيل حسابك المميز ✅", `مرحباً، تنبيهك «${nom}» مفعّل حتى ${d}. ستصلك كل صباح الصفقات الجديدة وتذكيرات الآجال. ${app}`],
  }[langue] || null;
  const t = T || ["Votre accès Premium est activé ✅", ""];
  return { sujet: t[0], texte: t[1] };
}

function bienvenue_(email, nom, fin, langue) {
  const m = msgBienvenue_(langue, nom, fin);
  MailApp.sendEmail({ to: email, subject: m.sujet, body: m.texte, name: "Alertes Marchés",
    htmlBody: `<div style="font-family:Arial,sans-serif;max-width:560px"><div style="background:#12325b;color:#fff;padding:18px;border-radius:12px 12px 0 0"><b style="font-size:18px">Alertes Marchés</b></div><div style="border:1px solid #e3e7ee;border-top:0;padding:18px;border-radius:0 0 12px 12px"><h2 style="color:#12325b;margin-top:0">${m.sujet}</h2><p style="font-size:15px">${m.texte}</p></div></div>` });
}

// ------------------------------------------------------------------ envoi des alertes du matin (appelé par GitHub)
function envoyer_(d) {
  if (d.token !== prop("TOKEN", "")) return json_({ ok: false, err: "token" });
  let n = 0;
  for (const m of (d.messages || []).slice(0, 90)) {
    if (MailApp.getRemainingDailyQuota() < 1) break;
    MailApp.sendEmail({ to: m.to, subject: m.subject, body: m.text || "", htmlBody: m.html || "", name: "Alertes Marchés" });
    n++;
  }
  return json_({ ok: true, envoyes: n, quota: MailApp.getRemainingDailyQuota() });
}

// Lance cette fonction une fois depuis l'éditeur pour créer le tableau et autoriser l'envoi d'e-mails.
function installer() {
  feuille_();
  comptes_();
  if (!prop("TOKEN", "")) P().setProperty("TOKEN", Utilities.getUuid() + Utilities.getUuid());
  if (!prop("DUREE_JOURS", "")) P().setProperty("DUREE_JOURS", "30");
  if (!prop("ADMIN_EMAIL", "")) P().setProperty("ADMIN_EMAIL", Session.getEffectiveUser().getEmail());
  Logger.log("Prêt. TOKEN = " + prop("TOKEN") + "  (à copier dans le secret GitHub APPS_SCRIPT_TOKEN)");
}

// Lance cette fonction une fois pour autoriser l'envoi d'e-mails.
function testerEmail() {
  MailApp.sendEmail(Session.getEffectiveUser().getEmail(), "Test Alertes Marchés", "Les e-mails fonctionnent ✅");
}
