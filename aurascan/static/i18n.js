/* AuraScan Kiswahili: switches menus, headings, buttons and common words to Kiswahili.
   Works by translating visible text that exactly matches a known phrase, so no page code changes
   and anything not in the list simply stays in English. Choice is remembered on this device. */
(function () {
  "use strict";
  const SW = {
    // menu
    "Dashboard": "Dashibodi", "Live Recognition": "Utambuzi wa Moja kwa Moja", "People": "Watu", "Member Lookup": "Tafuta Mwanachama",
    "Attendance": "Mahudhurio", "Reports": "Ripoti", "Access Log": "Kumbukumbu ya Kuingia", "Cameras & Check-points": "Kamera na Vituo",
    "Doors & Gates": "Milango na Geti", "Face Devices & Tablets": "Vifaa vya Uso na Tablet", "Emergency Roll Call": "Hesabu ya Dharura",
    "SMS & WhatsApp": "SMS na WhatsApp", "M-PESA Payments": "Malipo ya M-PESA", "Developers / API": "Wasanidi / API", "Settings": "Mipangilio",
    "Licence": "Leseni", "Register & Import": "Sajili na Leta Orodha", "Shifts & Leave": "Zamu na Likizo", "Visitors": "Wageni", "School": "Shule",
    "Insights": "Uchambuzi", "Trust & Privacy": "Usalama wa Data", "Delete data": "Futa data", "Whose data?": "Data ya nani?", "What to delete?": "Nini kifutwe?", "From when?": "Tangu lini?", "WhatsApp Assistant": "Msaidizi wa WhatsApp", "Instagram Assistant": "Msaidizi wa Instagram", "Organisation Brain": "Ubongo wa Shirika", "Play when AuraScan opens": "Cheza muziki AuraScan ikifunguka", "Manage songs": "Simamia nyimbo", "Music": "Muziki", "Neurons": "Niuroni", "Synapses": "Viungo", "Signals today": "Ishara leo", "Self-running & Cloud": "Kujiendesha na Wingu",
    "Messages & Money": "Ujumbe na Pesa", "System": "Mfumo", "Log out": "Toka", "⤓ Install AuraScan app": "⤓ Sakinisha programu ya AuraScan",
    // common
    "Save": "Hifadhi", "Cancel": "Ghairi", "Delete": "Futa", "Edit": "Hariri", "Add": "Ongeza", "Remove": "Ondoa", "Close": "Funga", "Search": "Tafuta",
    "Name": "Jina", "Full name": "Jina kamili", "Phone": "Simu", "Email": "Barua pepe", "Role": "Wadhifa", "Group": "Kikundi", "Class": "Darasa",
    "Date": "Tarehe", "Day": "Siku", "Time": "Saa", "From": "Kuanzia", "To": "Hadi", "Status": "Hali", "Reason": "Sababu", "Type": "Aina",
    "Present": "Wamefika", "Absent": "Hawapo", "Late": "Wamechelewa", "On time": "Kwa wakati", "Today": "Leo", "Yes": "Ndiyo", "No": "Hapana",
    "Check in": "Ingia", "Check out": "Toka", "Approve": "Idhinisha", "Reject": "Kataa", "Show": "Onyesha", "Preview": "Hakiki", "Import": "Leta",
    "Export": "Hamisha", "Download": "Pakua", "Print": "Chapisha", "Back": "Rudi", "Next": "Ifuatayo", "Skip": "Ruka", "Stop": "Simama",
    "Everyone": "Wote", "All": "Wote", "Nobody here.": "Hakuna mtu hapa.", "Nothing yet.": "Bado hakuna kitu.",
    "Approved": "Imeidhinishwa", "Pending": "Inasubiri", "Rejected": "Imekataliwa", "Given": "Imetolewa", "Refused": "Imekataliwa", "Withdrawn": "Imeondolewa",
    "Not recorded": "Haijarekodiwa", "Expected": "Anatarajiwa", "On site": "Yuko ndani", "Left": "Ameondoka", "Online": "Mtandaoni", "Offline": "Nje ya mtandao",
    // 3.0 tabs and headings
    "⚡ Fast registration": "⚡ Usajili wa haraka", "📥 Import a list": "📥 Leta orodha", "🧠 Face re-learning": "🧠 Kujifunza uso upya",
    "🕘 Shifts": "🕘 Zamu", "🌴 Leave": "🌴 Likizo", "📅 Holidays": "📅 Sikukuu", "💰 Payroll / timesheets": "💰 Mishahara / saa za kazi",
    "🧾 Today": "🧾 Leo", "🚩 Watchlist": "🚩 Orodha ya uangalizi", "📚 Lessons": "📚 Vipindi", "📝 Exams": "📝 Mitihani", "🧒 Safe pick-up": "🧒 Kuchukua mtoto salama",
    "🎓 Promotion": "🎓 Kupandisha madarasa", "🔒 Encryption": "🔒 Usimbaji fiche", "✍ Consent": "✍ Idhini", "🗑 Retention": "🗑 Muda wa kuhifadhi",
    "✅ DPA checklist": "✅ Orodha ya Sheria ya Data", "🩺 Health": "🩺 Afya ya mfumo", "☁ Off-site backup": "☁ Nakala nje ya ofisi", "⬆ Updates": "⬆ Masasisho",
    "🌍 AuraScan Cloud": "🌍 Wingu la AuraScan", "Today's visitors": "Wageni wa leo", "Today's lessons": "Vipindi vya leo", "Timetable": "Ratiba",
    "Early warning": "Tahadhari ya mapema", "What stands out": "Mambo muhimu", "Weekly attendance": "Mahudhurio ya kila wiki", "By weekday": "Kwa siku ya wiki",
    "Groups (last 4 weeks)": "Vikundi (wiki 4 zilizopita)", "Consent": "Idhini", "Shifts": "Zamu", "Exams": "Mitihani", "Watchlist": "Orodha ya uangalizi",
    "Release a child": "Ruhusu mtoto kuondoka", "Picked up today": "Waliochukuliwa leo", "End-of-year promotion": "Kupandisha madarasa mwisho wa mwaka",
    "Automatic deletion": "Kufuta kiotomatiki", "Documents": "Nyaraka", "Contacts": "Mawasiliano", "Try it": "Jaribu", "Recent conversations": "Mazungumzo ya karibuni",
    "Connect your provider": "Unganisha mtoa huduma", "Install an update pack": "Sakinisha sasisho", "Undo an update": "Rudisha sasisho", "Restart": "Washa upya",
    "Private health link": "Kiungo binafsi cha afya ya mfumo", "Automatic off-site backup": "Nakala ya kiotomatiki nje ya ofisi", "Timesheet summary": "Muhtasari wa saa za kazi",
    "+ New visitor": "+ Mgeni mpya", "+ Add leave": "+ Ongeza likizo", "+ Add shift": "+ Ongeza zamu", "+ Add lesson": "+ Ongeza kipindi", "+ New exam": "+ Mtihani mpya",
    "📷 Scan face": "📷 Changanua uso", "📷 Face": "📷 Uso", "Badge": "Beji", "Register": "Sajili", "Sync now": "Sawazisha sasa", "Back up now": "Hifadhi nakala sasa",
    "Run now": "Endesha sasa", "Send now": "Tuma sasa", "Ask": "Uliza", "Connect": "Unganisha", "Disconnect": "Tenganisha",
    // existing pages (most visible words)
    "Live": "Moja kwa moja", "Check-points": "Vituo", "Movement log": "Kumbukumbu ya mienendo", "Add person": "Ongeza mtu", "+ Add person": "+ Ongeza mtu",
    "Total people": "Jumla ya watu", "Present today": "Waliofika leo", "Late today": "Waliochelewa leo", "Absent today": "Wasiofika leo",
    "Recent activity": "Shughuli za karibuni", "Security alerts": "Tahadhari za usalama", "Start camera": "Washa kamera", "Stop camera": "Zima kamera",
  };
  const KEY = "aura_lang";
  let lang = localStorage.getItem(KEY) || "en";
  const orig = new WeakMap();
  const origAttr = new WeakMap();
  function tr(node) {
    if (node.nodeType === 3) {
      const raw = orig.has(node) ? orig.get(node) : node.nodeValue;
      const t = raw.trim();
      if (!t || t.length > 80) return;
      if (lang === "sw" && SW[t]) { if (!orig.has(node)) orig.set(node, raw); const v = raw.replace(t, SW[t]); if (node.nodeValue !== v) node.nodeValue = v; }
      else if (lang !== "sw" && orig.has(node)) { if (node.nodeValue !== raw) node.nodeValue = raw; }
      return;
    }
    if (node.nodeType !== 1 || node.tagName === "SCRIPT" || node.tagName === "STYLE" || node.tagName === "CODE" || node.tagName === "PRE" || node.isContentEditable) return;
    if (node.placeholder) {
      const raw = origAttr.has(node) ? origAttr.get(node) : node.placeholder;
      if (lang === "sw" && SW[raw.trim()]) { origAttr.set(node, raw); node.placeholder = SW[raw.trim()]; } else if (lang !== "sw" && origAttr.has(node)) node.placeholder = raw;
    }
    for (const c of node.childNodes) tr(c);
  }
  let busy = false;
  const obs = new MutationObserver((muts) => {
    if (busy || lang !== "sw") return;
    busy = true;
    try { for (const m of muts) { if (m.type === "characterData") tr(m.target); else m.addedNodes.forEach(tr); } } finally { busy = false; }
  });
  function apply() {
    busy = true;
    try { tr(document.body); } finally { busy = false; }
    document.documentElement.lang = lang === "sw" ? "sw" : "en";
    document.querySelectorAll("[data-lang-toggle]").forEach((b) => (b.textContent = lang === "sw" ? "EN" : "SW"));
  }
  function set(l) { lang = l; localStorage.setItem(KEY, l); apply(); }
  window.AuraLang = { set, get: () => lang, dict: SW };
  function init() {
    document.querySelectorAll(".side-actions, .mobile-top > div:last-child").forEach((box) => {
      if (box.querySelector("[data-lang-toggle]")) return;
      const b = document.createElement("button");
      b.className = "btn ghost small"; b.dataset.langToggle = "1"; b.title = "English / Kiswahili"; b.setAttribute("aria-label", "Switch language English / Kiswahili");
      b.onclick = () => set(lang === "sw" ? "en" : "sw");
      box.insertBefore(b, box.firstChild);
    });
    obs.observe(document.body, { childList: true, subtree: true, characterData: true });
    apply();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
