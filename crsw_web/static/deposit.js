/* CRSW web deposit form.
   The server is the authority on every rule; this script only previews,
   pre-flags noise using the rules the server embeds in the page, and
   drives the three calls: POST /deposits, PUT each file, POST finalise. */
(function () {
  "use strict";
  var RULES = JSON.parse(document.getElementById("rules").textContent);
  var form = document.getElementById("deposit-form");
  var $ = function (id) { return document.getElementById(id); };
  var files = [];          // {file, member, noise, include, refused, archive, row}

  // ----- deposit slip preview ---------------------------------------
  function slug(s) {
    return (s || "").toLowerCase().replace(/ /g, "-").replace(/[^a-z0-9-]/g, "")
      .replace(/-{2,}/g, "-").replace(/^-+|-+$/g, "");
  }
  function val(name) {
    var el = form.elements[name];
    if (!el) return "";
    if (el.length !== undefined && el[0] && el[0].type === "radio") {
      for (var i = 0; i < el.length; i++) if (el[i].checked) return el[i].value;
      return "";
    }
    return el.value.trim();
  }
  // Every chosen value of a multi-select, a checkbox group or a row of
  // pills (hidden inputs): provider, places, the extra domains.
  function vals(name) {
    var out = [];
    Array.prototype.forEach.call(form.querySelectorAll('[name="' + name + '"]'), function (el) {
      if (el.tagName === "SELECT") {
        Array.prototype.forEach.call(el.selectedOptions, function (o) { if (o.value) out.push(o.value); });
      } else if (el.type === "hidden" ? el.value : (el.checked && el.value)) {
        out.push(el.value);
      }
    });
    return out;
  }
  function part(v, ph) { return v ? v : '<span class="ph">' + ph + "</span>"; }
  function updateSlip() {
    var ds = slug(val("dataset"));
    $("path-preview").innerHTML = [
      part(val("strand"), "strand"), part(slug(val("project")), "project"),
      part(val("sensitivity"), "sensitivity"), part(val("state"), "state"),
      part(ds, "dataset")].join("/") + "/";
    $("record-preview").innerHTML = "dataset." + part(ds, "dataset") + ".json";
    var sel = $("domain");
    var opt = sel.options[sel.selectedIndex];
    var steward = opt && opt.dataset.steward && opt.dataset.steward !== "TBC" ? opt.dataset.steward : "";
    $("slip-steward").textContent = steward || (opt && opt.value ? "to be confirmed" : "set by the domain");
    $("steward-hint").textContent = steward ? "Steward: " + steward : "The steward is set by the domain.";
    var lic = $("license");
    if (!lic.value) lic.placeholder = val("sensitivity") === "amber" ? "internal-only" : "CC-BY-4.0";
    var kept = files.filter(wanted);
    $("slip-files").textContent = kept.length ? kept.length + " file" + (kept.length === 1 ? "" : "s") + ", " + human(kept.reduce(function (n, f) { return n + f.file.size; }, 0)) : "none yet";
  }
  form.addEventListener("input", updateSlip);
  form.addEventListener("change", updateSlip);
  // A derived dataset should say what it came from: open the origin
  // section when that source type is chosen.
  $("source_type").addEventListener("change", function () {
    if (this.value === "derived") $("origin").open = true;
  });
  $("abstract").addEventListener("input", function () {
    var n = this.value.trim() ? this.value.trim().split(/\s+/).length : 0;
    $("wordcount").textContent = n + " word" + (n === 1 ? "" : "s");
  });
  // r11 §2.4: who the creator is depends on the state of the data.
  var CREATOR_HINT = {
    "0_raw": "For third-party data as received: the originating organisation, e.g. ACLED. Filled from the provider when one is chosen.",
    "1_interim": "The Centre researcher or team responsible; the originator is reached through Derived from.",
    "2_final": "The Centre researcher or team responsible; the originator is reached through Derived from."
  };
  function creatorHint() {
    var h = $("creator-hint");
    if (h) h.textContent = CREATOR_HINT[val("state")] || "Person or team intellectually responsible.";
  }
  form.addEventListener("change", function (ev) {
    if (ev.target && ev.target.name === "state") creatorHint();
  });

  // ----- files --------------------------------------------------------
  function human(n) {
    var u = ["B", "KB", "MB", "GB", "TB"], i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1) : n) + " " + u[i];
  }
  function isNoise(member) {
    var parts = member.split("/"), name = parts[parts.length - 1];
    if (RULES.noise_file_names.indexOf(name) >= 0) return true;
    for (var i = 0; i < RULES.noise_file_prefixes.length; i++) if (name.indexOf(RULES.noise_file_prefixes[i]) === 0) return true;
    for (var j = 0; j < parts.length - 1; j++) if (RULES.noise_dir_names.indexOf(parts[j]) >= 0) return true;
    return false;
  }
  // r13: what the store does not take. The lists are crsw_deposit's own
  // (RULES); the server refuses the same files, this only says so sooner.
  function extensionOf(member) {
    var name = member.split("/").pop().replace(/[. ]+$/, "");
    var dot = name.lastIndexOf(".");
    return dot <= 0 ? "" : name.slice(dot + 1).toLowerCase();
  }
  function refusedName(member) {
    var ext = extensionOf(member);
    var kind = Object.prototype.hasOwnProperty.call(RULES.refused_extensions, ext) ? RULES.refused_extensions[ext] : null;
    return kind ? kind + " (." + ext + ")" : null;
  }
  function isArchive(member) { return RULES.archive_extensions.indexOf(extensionOf(member)) >= 0; }
  function shebangInterpreter(bytes) {
    if (bytes.length < 2 || bytes[0] !== 0x23 || bytes[1] !== 0x21) return "";
    var line = "";
    for (var i = 2; i < bytes.length && bytes[i] !== 0x0a; i++) line += String.fromCharCode(bytes[i]);
    var tokens = line.trim().split(/\s+/).filter(function (t) { return t; });
    if (!tokens.length) return "";
    function bare(t) { return t.replace(/\\/g, "/").split("/").pop().toLowerCase(); }
    var name = bare(tokens[0]);
    if (name !== "env") return name;
    for (var j = 1; j < tokens.length; j++) {
      if (tokens[j].charAt(0) === "-" || tokens[j].indexOf("=") >= 0) continue;
      return bare(tokens[j]);
    }
    return "";
  }
  function refusedContent(bytes) {
    var hex = "";
    for (var i = 0; i < Math.min(bytes.length, 8); i++) hex += (bytes[i] < 16 ? "0" : "") + bytes[i].toString(16);
    if (hex.indexOf(RULES.windows_magic) === 0) {
      for (var k = 2; k < Math.min(bytes.length, RULES.windows_header_bytes); k++) if (bytes[k] === 0) return RULES.windows_kind;
    }
    for (var m = 0; m < RULES.refused_magics.length; m++) if (hex.indexOf(RULES.refused_magics[m][0]) === 0) return RULES.refused_magics[m][1];
    if (RULES.shell_interpreters.indexOf(shebangInterpreter(bytes)) >= 0) return RULES.shell_kind;
    return null;
  }
  // Read a file's opening bytes and mark it if it is a program under
  // another name. Nothing is sent anywhere; a browser that cannot do
  // this leaves the check to the server.
  function sniff(f) {
    if (!f.file.slice || !window.FileReader) return;
    var reader = new FileReader();
    reader.onload = function () {
      var kind = refusedContent(new Uint8Array(reader.result));
      if (!kind || f.refused) return;
      f.refused = "starts like " + kind + ", whatever its name";
      if (files.indexOf(f) >= 0 && !$("submit").disabled) renderFiles(0);
    };
    try { reader.readAsArrayBuffer(f.file.slice(0, RULES.sniff_bytes)); } catch (e) { /* the server checks */ }
  }
  function wanted(f) { return !f.refused && (!f.noise || f.include); }
  function memberFor(file, fromFolder) {
    var rel = file.webkitRelativePath || file.name;
    if (fromFolder && rel.indexOf("/") > 0) rel = rel.slice(rel.indexOf("/") + 1); // the folder's own name is never part of the key
    return rel.normalize ? rel.normalize("NFC") : rel;
  }
  function addFiles(list, fromFolder) {
    var seen = {};
    files.forEach(function (f) { seen[f.member] = true; });
    var dropped = 0;
    Array.prototype.forEach.call(list, function (file) {
      var member = memberFor(file, fromFolder);
      if (seen[member]) { dropped++; return; }
      seen[member] = true;
      var f = { file: file, member: member, noise: isNoise(member), include: false,
                refused: refusedName(member), archive: isArchive(member) };
      files.push(f);
      if (!f.refused) sniff(f);
    });
    files.sort(function (a, b) { return a.member < b.member ? -1 : a.member > b.member ? 1 : 0; });
    renderFiles(dropped);
  }
  function renderFiles(dropped) {
    var tbody = $("files").querySelector("tbody");
    tbody.innerHTML = "";
    var noise = 0, refused = 0, total = 0;
    files.forEach(function (f) {
      var tr = document.createElement("tr");
      if (f.refused) { tr.className = "refused"; refused++; }
      else if (f.noise) { tr.className = "noise"; noise++; }
      var td1 = document.createElement("td");
      td1.textContent = f.member;
      if (f.refused || f.archive) {
        var why = document.createElement("span"); why.className = "why";
        why.textContent = f.refused ? "not accepted: " + f.refused : "archive: contents are not checked";
        td1.appendChild(why);
      }
      if (f.noise && !f.refused) {
        var lab = document.createElement("label");
        var cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = f.include;
        cb.addEventListener("change", function () { f.include = cb.checked; updateSlip(); destination.refresh(); });
        lab.appendChild(cb); lab.appendChild(document.createTextNode(" include anyway"));
        td1.appendChild(lab);
      }
      var td2 = document.createElement("td"); td2.className = "num"; td2.textContent = human(f.file.size);
      var td3 = document.createElement("td");
      td3.innerHTML = '<span class="bar"><i></i></span><span class="state"></span>';
      tr.appendChild(td1); tr.appendChild(td2); tr.appendChild(td3);
      tbody.appendChild(tr);
      f.row = tr;
      if (wanted(f)) total += f.file.size;
    });
    $("files").hidden = !files.length;
    $("files-empty").hidden = !!files.length;
    $("clear-files").hidden = !files.length;
    $("files-summary").textContent = files.length + " file" + (files.length === 1 ? "" : "s") + (noise ? ", " + noise + " excluded as OS noise (tick to include)" : "") + (refused ? ", " + refused + " not accepted (programs and macro files are not deposited)" : "");
    $("files-total").textContent = human(total);
    var note = $("picker-note");
    note.hidden = !dropped;
    if (dropped) note.textContent = dropped + " already in the list, skipped.";
    updateSlip();
    if (!$("submit").disabled) destination.refresh();
  }
  $("pick-files").addEventListener("change", function () { addFiles(this.files, false); this.value = ""; });
  $("pick-folder").addEventListener("change", function () { addFiles(this.files, true); this.value = ""; });
  $("clear-files").addEventListener("click", function () { files = []; renderFiles(0); });

  // ----- pill pickers: type, pick from the list, it becomes a pill --------
  // One widget for spatial coverage (the UN M49 places) and provider
  // (the vocabulary's list). `items` are {code, label, detail, search}:
  // matching is on the label (prefix matches first), the code and the
  // extra search strings; each chosen item is a pill holding a hidden
  // input named `name`, so the form posts a list as before.
  function pillPicker(opts) {
    var search = $(opts.search), list = $(opts.results), pills = $(opts.pills);
    if (!search) return { add: function () {}, set: function () {}, lock: function () {} };
    var byCode = {};
    opts.items.forEach(function (p) { byCode[p.code] = p; });
    var active = -1, shown = [];
    function chosen() {
      return Array.prototype.map.call(pills.querySelectorAll('input[name="' + opts.name + '"]'), function (i) { return i.value; });
    }
    // `quiet` adds the pill without the picker's side effects (a
    // provider filling the licence): used when showing stored values.
    function add(code, quiet) {
      if (!code || chosen().indexOf(code) >= 0) return;
      var p = byCode[code] || { code: code, label: code, detail: "", search: [] };
      var pill = document.createElement("span"); pill.className = "pill"; pill.dataset.code = code;
      pill.appendChild(document.createTextNode(p.label + " "));
      var c = document.createElement("code"); c.textContent = code; pill.appendChild(c);
      var x = document.createElement("button"); x.type = "button"; x.textContent = "×";
      x.setAttribute("aria-label", "Remove " + p.label);
      x.addEventListener("click", function () { pill.remove(); search.focus(); });
      pill.appendChild(x);
      var hidden = document.createElement("input"); hidden.type = "hidden"; hidden.name = opts.name; hidden.value = code;
      pill.appendChild(hidden);
      pills.appendChild(pill);
      if (!quiet && opts.onAdd && byCode[code]) opts.onAdd(byCode[code]);
    }
    // Only codes the list knows: a stored code that has since left it
    // would be refused by the service with no way to remove it here,
    // and the stored record keeps it whatever this form sends (r14).
    function set(codes) {
      pills.textContent = "";
      (codes || []).forEach(function (code) { if (byCode[code]) add(code, true); });
    }
    function close() { list.hidden = true; list.textContent = ""; shown = []; active = -1; }
    function lock(on) {
      search.hidden = on;
      pills.classList.toggle("locked", on);
      if (on) close();
    }
    function matches(q) {
      var have = chosen();
      var starts = [], contains = [];
      opts.items.forEach(function (p) {
        if (have.indexOf(p.code) >= 0) return;
        var label = p.label.toLowerCase();
        if (label.indexOf(q) === 0) starts.push(p);
        else if (label.indexOf(q) >= 0 || p.code.toLowerCase().indexOf(q) >= 0 ||
                 (p.search || []).some(function (a) { return a.toLowerCase().indexOf(q) >= 0; })) contains.push(p);
      });
      return starts.concat(contains).slice(0, 12);
    }
    function render() {
      var q = search.value.trim().toLowerCase();
      if (!q) { close(); return; }
      shown = matches(q); active = -1;
      list.textContent = "";
      if (!shown.length) {
        var none = document.createElement("li"); none.className = "empty"; none.textContent = opts.nothing;
        list.appendChild(none);
      }
      shown.forEach(function (p, i) {
        var li = document.createElement("li");
        var b = document.createElement("button"); b.type = "button";
        var name = document.createElement("strong"); name.textContent = p.label;
        var detail = document.createElement("small");
        detail.textContent = (p.detail ? p.detail + " · " : "") + p.code;
        b.appendChild(name); b.appendChild(detail);
        b.addEventListener("mousedown", function (ev) { ev.preventDefault(); });   // keep focus in the box
        b.addEventListener("click", function () { pick(i); });
        li.appendChild(b); list.appendChild(li);
      });
      list.hidden = false;
    }
    function highlight() {
      Array.prototype.forEach.call(list.querySelectorAll("li"), function (li, i) { li.classList.toggle("active", i === active); });
    }
    function pick(i) {
      if (i < 0 || i >= shown.length) return;
      add(shown[i].code);
      search.value = "";
      close();
      search.focus();
    }
    search.addEventListener("input", render);
    search.addEventListener("focus", render);
    search.addEventListener("blur", function () { setTimeout(close, 150); });
    search.addEventListener("keydown", function (ev) {
      if (list.hidden) return;
      if (ev.key === "ArrowDown") { ev.preventDefault(); active = Math.min(active + 1, shown.length - 1); highlight(); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); active = Math.max(active - 1, 0); highlight(); }
      else if (ev.key === "Enter") { ev.preventDefault(); pick(active >= 0 ? active : 0); }
      else if (ev.key === "Escape") { close(); }
    });
    return { add: add, set: set, lock: lock };
  }
  function pageJson(id) {
    var el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : [];
  }
  // Spatial coverage: matching also on the labels of what contains the place.
  var placeWidget = pillPicker({
    search: "place-search", results: "place-results", pills: "place-pills", name: "spatial",
    nothing: "No place matches.",
    items: pageJson("places").map(function (p) {
      return { code: p.code, label: p.label, search: p.path,
               detail: p.path.length ? "in " + p.path.join(" › ") : "" };
    })
  });
  // Provider (r11 §3): the entry carries the default rights statement
  // and, for raw data, the originating organisation; picking fills both
  // where they are still blank.
  var providerWidget = pillPicker({
    search: "provider-search", results: "provider-results", pills: "provider-pills", name: "provider",
    nothing: "No provider matches. Name it under \"Provider not listed?\".",
    items: pageJson("providers").map(function (p) {
      return { code: p.slug, label: p.name, search: [p.url || "", p.rights || ""], detail: p.url || "",
               name: p.name, url: p.url, rights: p.rights };
    }),
    onAdd: function (p) {
      var lic = $("license"), cr = $("creator");
      if (!lic.value && p.rights) {
        lic.value = p.rights;
        lic.closest(".field").querySelector(".hint").textContent = "From the provider's entry; edit it if your agreement differs.";
      }
      if (!cr.value && val("state") === "0_raw" && p.name) cr.value = p.name;
      var hint = $("provider-hint");
      if (hint && p.url) hint.textContent = p.name + ": " + p.url;
    }
  });

  // ----- the upstream-dataset lookup (read role only) -------------------
  // Searches /datasets.json and appends the chosen identifier as a new
  // line of the derived-from box, so the reference is found, not typed.
  (function () {
    var open = $("lookup-open"), close = $("lookup-close"), panel = $("lookup-panel"),
        q = $("lookup-q"), list = $("lookup-results"), box = $("derived_from");
    if (!open) return;
    var timer = null, seq = 0;
    function show(on) {
      panel.hidden = !on;
      open.setAttribute("aria-expanded", on ? "true" : "false");
      if (on) { q.focus(); search(); } else { open.focus(); }
    }
    function addLine(identifier) {
      var lines = box.value.split(/\r?\n/).filter(function (l) { return l.trim(); });
      if (lines.indexOf(identifier) < 0) lines.push(identifier);
      box.value = lines.join("\n") + "\n";
      box.dispatchEvent(new Event("input", { bubbles: true }));
      panel.hidden = true;
      open.setAttribute("aria-expanded", "false");
      box.focus();
    }
    function render(items) {
      list.textContent = "";
      if (!items.length) {
        var none = document.createElement("li"); none.className = "empty";
        none.textContent = q.value.trim() ? "Nothing matches." : "No datasets in the index yet.";
        list.appendChild(none);
        return;
      }
      items.forEach(function (d) {
        var li = document.createElement("li");
        var b = document.createElement("button"); b.type = "button";
        var name = document.createElement("strong"); name.textContent = d.dataset + " ";
        var tag = document.createElement("span"); tag.className = "tag sens " + d.sensitivity; tag.textContent = d.sensitivity;
        var id = document.createElement("code"); id.textContent = d.identifier;
        var ab = document.createElement("small"); ab.textContent = d.abstract || "";
        b.appendChild(name); b.appendChild(tag); b.appendChild(document.createElement("br"));
        b.appendChild(id); b.appendChild(document.createElement("br")); b.appendChild(ab);
        b.addEventListener("click", function () { addLine(d.identifier); });
        li.appendChild(b); list.appendChild(li);
      });
    }
    function search() {
      var mine = ++seq;
      fetch("/datasets.json?limit=20&q=" + encodeURIComponent(q.value.trim()), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : { datasets: [] }; })
        .then(function (body) { if (mine === seq) render(body.datasets || []); })
        .catch(function () { if (mine === seq) render([]); });
    }
    open.addEventListener("click", function () { show(panel.hidden); });
    close.addEventListener("click", function () { show(false); });
    q.addEventListener("input", function () {
      clearTimeout(timer); timer = setTimeout(search, 200);
    });
    panel.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.preventDefault(); show(false); }
    });
  })();

  // ----- the description of a dataset that exists (r14) ------------------
  // A deposit to an existing dataset adds files and never changes its
  // description, so the form shows the stored one and locks it. The
  // fields are still sent (the service checks them as before); the
  // promoter keeps the stored description whatever arrives. What the
  // researcher had typed is put back if they move to another name.
  var description = (function () {
    var TEXTS = ["abstract", "license", "creator", "source_detail", "spatial_note", "notes", "provider_other"];
    var SELECTS = ["domain", "source_type"];
    var OPEN = ["version", "coverage_start", "coverage_end"];   // a deposit may still change these
    var VERSION_HINT = "Two integers, like 3-0.";
    var saved = null;     // the form as typed, while a stored description is shown
    var shownFor = null, shownStale = {};   // which dataset's, so a repeat lookup leaves edits alone
    function boxes(name) { return Array.prototype.slice.call(form.querySelectorAll('input[name="' + name + '"]')); }
    function hasOption(sel, value) {
      return Array.prototype.some.call(sel.options, function (o) { return o.value === value; });
    }
    function read() {
      var s = { subject: vals("subject"), domain_extra: vals("domain_extra"),
                provider: vals("provider"), spatial: vals("spatial") };
      TEXTS.concat(SELECTS, OPEN).forEach(function (id) { s[id] = $(id).value; });
      return s;
    }
    function write(s) {
      TEXTS.concat(OPEN).forEach(function (id) { $(id).value = s[id] || ""; });
      SELECTS.forEach(function (id) { $(id).value = hasOption($(id), s[id] || "") ? (s[id] || "") : ""; });
      boxes("subject").forEach(function (c) { c.checked = s.subject.indexOf(c.value) >= 0; });
      boxes("domain_extra").forEach(function (c) { c.checked = s.domain_extra.indexOf(c.value) >= 0; });
      providerWidget.set(s.provider);
      placeWidget.set(s.spatial);
      $("abstract").dispatchEvent(new Event("input", { bubbles: true }));
      updateSlip();
    }
    // The record's values (deposit_logic.defaults_from_record) as a form.
    // Version and coverage start from the record's and stay editable.
    function fromRecord(d, typed) {
      var domain = Array.isArray(d.domain) ? d.domain : (d.domain ? [d.domain] : []);
      return { abstract: d.abstract, license: d.license, creator: d.creator,
               source_detail: d.source_detail, spatial_note: d.spatial_note, notes: d.notes,
               provider_other: "", domain: domain[0], source_type: d.source_type,
               subject: d.subject || [], domain_extra: domain.slice(1),
               provider: d.provider || [], spatial: d.spatial || [],
               version: d.version || typed.version,
               coverage_start: d.coverage_start || typed.coverage_start,
               coverage_end: d.coverage_end || typed.coverage_end };
    }
    // `open` names the groups left for the researcher because the stored
    // value cannot be shown (a category no longer in the list).
    function lock(on, open) {
      open = open || {};
      function mark(el, off) { var f = el && el.closest(".field"); if (f) f.classList.toggle("locked", on && !off); }
      TEXTS.forEach(function (id) { $(id).readOnly = on; mark($(id)); });
      SELECTS.forEach(function (id) { $(id).disabled = on && !open[id]; mark($(id), open[id]); });
      boxes("subject").forEach(function (c) { c.disabled = on && !open.subject; mark(c, open.subject); });
      boxes("domain_extra").forEach(function (c) { c.disabled = on && !open.domain; });
      providerWidget.lock(on); placeWidget.lock(on);
      mark($("provider-pills")); mark($("place-pills"));
    }
    return {
      // Show and lock the stored description. Returns what could not be
      // shown, as {subject: true, domain: true}, for the panel to say.
      show: function (d, identifier) {
        if (saved && shownFor === identifier) return shownStale;
        if (!saved) saved = read();
        var have = boxes("subject").map(function (c) { return c.value; });
        var domain = Array.isArray(d.domain) ? d.domain[0] : d.domain;
        var stale = {
          subject: !(d.subject || []).length || (d.subject || []).some(function (t) { return have.indexOf(t) < 0; }),
          domain: !hasOption($("domain"), domain || "") || !domain
        };
        write(fromRecord(d, saved));
        lock(true, stale);
        if (d.version) {
          $("version").closest(".field").querySelector(".hint").textContent =
            "Currently " + d.version + ". Keep it, or raise it only if this is a new version of the dataset.";
        }
        shownFor = identifier; shownStale = stale;
        return stale;
      },
      release: function () {
        if (!saved) return;
        lock(false);
        write(saved);
        saved = null; shownFor = null; shownStale = {};
        $("version").closest(".field").querySelector(".hint").textContent = VERSION_HINT;
      },
      shown: function () { return !!saved; }
    };
  })();

  // ----- the dataset this deposit lands in (read role only) -------------
  // As the researcher names the dataset, /deposits/lookup says whether it
  // exists, what is in it, a same-named dataset elsewhere in the project,
  // near-matches, and deposits still waiting for promotion. The panel
  // under the dataset field says what will happen before any upload.
  var dest = null;             // the last lookup's answer, or null
  var destination = (function () {
    var panel = $("destination");
    if (!panel) return { confirm: function () { return false; }, manifest: function () { return null; },
                         blocked: function () { return null; }, pending: function () { return false; },
                         refresh: function () {} };
    var text = $("destination-text"), notes = $("destination-notes"),
        existing = $("destination-existing"), confirmBox = $("confirm-existing"),
        restricted = $("restricted"), restrictedNote = $("restricted-note"),
        strandStatus = $("strand-status");
    var timer = null, seq = 0, rows = [], rowsStrand = "";

    // Names already in use, each once, with a word on what it holds.
    function named(items, key, detail) {
      var by = {}, out = [];
      items.forEach(function (r) {
        if (!r[key]) return;
        if (!by[r[key]]) { by[r[key]] = { name: r[key], rows: [] }; out.push(by[r[key]]); }
        by[r[key]].rows.push(r);
      });
      out.forEach(function (n) { n.detail = detail(n.rows); });
      return out.sort(function (a, b) { return a.name < b.name ? -1 : a.name > b.name ? 1 : 0; });
    }
    function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }
    function projectNames() {
      return named(rows, "project", function (rs) {
        return plural(named(rs, "dataset", function () { return ""; }).length, "dataset");
      });
    }
    function datasetNames() {
      var project = slug(val("project"));
      return named(rows.filter(function (r) { return !project || r.project === project; }), "dataset", function (rs) {
        return rs.map(function (r) { return (project ? "" : r.project + " · ") + r.sensitivity + " " + r.state; }).join(", ");
      });
    }
    function status(textContent) {
      if (!strandStatus) return;
      strandStatus.textContent = textContent;
      strandStatus.hidden = !textContent;
    }
    // The strand's datasets, once per strand, feed both pickers. The
    // line under the strand says the list is loading, what it holds, or
    // that it could not be read (which is not the same as empty).
    function loadRows(strand) {
      if (!strand || strand === rowsStrand) return;
      rowsStrand = strand; rows = [];
      var name = strand.toUpperCase();
      status("Loading projects in " + name + "\u2026");
      fetch("/datasets.json?limit=500&strand=" + encodeURIComponent(strand), { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error("not read"); return r.json(); })
        .then(function (body) {
          if (strand !== rowsStrand) return;
          rows = body.datasets || [];
          // A dataset held at two states is one dataset, as on Find data.
          var p = projectNames().length, seen = {}, d = 0;
          rows.forEach(function (r) { var k = r.project + "/" + r.dataset; if (!seen[k]) { seen[k] = true; d++; } });
          status(rows.length ? plural(p, "project") + ", " + plural(d, "dataset") + " in " + name +
                               ". Click in Project or Dataset to pick one, or type a new name."
                             : "None yet in " + name + ": type the names for a new project and dataset.");
        })
        .catch(function () {
          if (strand !== rowsStrand) return;
          rows = [];       // not asked again on every keystroke: another strand and back retries
          status("Could not load the projects in " + name + ". You can still type the names; the note under Dataset will say whether it exists.");
        });
    }
    // A visible list under a name box: the names in use, narrowed as the
    // researcher types. Picking one fills the box; a new name is typed.
    function namePicker(input, list, names) {
      if (!input || !list) return;
      var shown = [], active = -1, picking = false;
      function close() { list.hidden = true; list.textContent = ""; shown = []; active = -1; }
      function render() {
        if (picking) return;
        var q = slug(input.value);
        var starts = [], contains = [];
        names().forEach(function (n) {
          var at = n.name.indexOf(q);
          if (!q || at === 0) starts.push(n); else if (at > 0) contains.push(n);
        });
        shown = starts.concat(contains); active = -1;
        if (!shown.length || (shown.length === 1 && shown[0].name === q)) { close(); return; }
        list.textContent = "";
        shown.forEach(function (n, i) {
          var item = document.createElement("li");
          var b = document.createElement("button"); b.type = "button";
          var name = document.createElement("strong"); name.textContent = n.name;
          var detail = document.createElement("small"); detail.textContent = n.detail;
          b.appendChild(name); b.appendChild(detail);
          b.addEventListener("mousedown", function (ev) { ev.preventDefault(); });   // keep focus in the box
          b.addEventListener("click", function () { pick(i); });
          item.appendChild(b); list.appendChild(item);
        });
        list.hidden = false;
      }
      function highlight() {
        Array.prototype.forEach.call(list.querySelectorAll("li"), function (item, i) { item.classList.toggle("active", i === active); });
      }
      function pick(i) {
        if (i < 0 || i >= shown.length) return;
        input.value = shown[i].name;
        close();
        picking = true;
        input.dispatchEvent(new Event("input", { bubbles: true }));   // the slip and the lookup follow
        picking = false;
      }
      input.addEventListener("input", render);
      input.addEventListener("focus", render);
      input.addEventListener("click", render);
      input.addEventListener("blur", function () { setTimeout(close, 150); });
      input.addEventListener("keydown", function (ev) {
        if (list.hidden) return;
        if (ev.key === "ArrowDown") { ev.preventDefault(); active = Math.min(active + 1, shown.length - 1); highlight(); }
        else if (ev.key === "ArrowUp") { ev.preventDefault(); active = Math.max(active - 1, 0); highlight(); }
        else if (ev.key === "Enter" && active >= 0) { ev.preventDefault(); pick(active); }
        else if (ev.key === "Escape") { close(); }
      });
    }
    namePicker($("project"), $("project-results"), projectNames);
    namePicker($("dataset"), $("dataset-results"), datasetNames);
    function li(textContent, code) {
      var el = document.createElement("li");
      el.appendChild(document.createTextNode(textContent));
      if (code) { var c = document.createElement("code"); c.textContent = code; el.appendChild(c); }
      notes.appendChild(el);
      return el;
    }
    function render(d) {
      dest = d;
      notes.textContent = ""; notes.hidden = true;
      existing.hidden = true; restricted.hidden = true; restrictedNote.hidden = true;
      panel.className = "destination";
      var stale = {};
      if (d && d.exists && d.summary && d.defaults && Object.keys(d.defaults).length) stale = description.show(d.defaults, d.identifier);
      else description.release();
      if (!d) { panel.hidden = true; return; }
      panel.hidden = false;
      var sum = d.summary;
      var clashes = [];
      if (d.exists && sum) {
        panel.classList.add("exists");
        // Chosen files whose path the dataset already holds. Whether the
        // contents differ is known only once a file is uploaded.
        var stored = {};
        (d.manifest || []).forEach(function (e) { stored[e.path] = true; });
        var chosen = files.filter(wanted);
        clashes = chosen.filter(function (f) { return stored[f.member]; }).map(function (f) { return f.member; });
        var fresh = chosen.length - clashes.length;
        text.innerHTML = "";
        text.appendChild(document.createTextNode(
          (!chosen.length ? "Your files" : fresh ? plural(fresh, "file") : "No new files") + " will be added to "));
        var code = document.createElement("code"); code.textContent = sum.dataset || d.identifier;
        code.title = d.identifier; text.appendChild(code);
        text.appendChild(document.createTextNode(" (version " + (sum.version || "?") + ", " + plural(sum.files, "file") +
          ", last changed " + (sum.modified || "").slice(0, 10) + (sum.depositor ? " by " + sum.depositor : "") +
          "). Its description stays as it is" + (description.shown() ? ", and is shown below" : "") +
          ". Nothing is removed."));
        existing.hidden = false;
      } else if (d.pending && d.pending.length) {
        panel.classList.add("pending");
        var p = d.pending[0];
        text.textContent = "A deposit to this dataset by " + p.user + " is waiting for promotion (" +
          plural(p.files, "file") + "). Your files will be added to the same dataset, and its description " +
          "will be the one given by whichever deposit is checked first.";
        existing.hidden = false;
      } else {
        panel.classList.add("new");
        text.textContent = "New dataset: it will be created at " + d.identifier + ".";
        restricted.hidden = false;
        restrictedNote.hidden = val("restricted") !== "yes";
      }
      if (!(d.exists || (d.pending && d.pending.length))) confirmBox.checked = false;
      // A file of the same name: say so before the upload, per file for
      // a few and as a count for many. Raw and released data are not
      // meant to be replaced; that is a warning here, not a refusal.
      if (clashes.length) {
        var tail = " the same name as a stored file. If the contents differ, " + (clashes.length === 1 ? "it" : "each") +
          " will replace the stored copy. The earlier copy is kept by storage versioning.";
        if (clashes.length <= 5) clashes.forEach(function (m) { li("", m).appendChild(document.createTextNode(" has" + tail)); });
        else li(clashes.length + " chosen files have" + tail);
        var state = val("state");
        if (state === "0_raw" || state === "2_final") {
          li(state === "0_raw" ? "Raw files" : "Released files")
            .appendChild(document.createTextNode(" are not meant to be replaced. Consider a new file name, or a new dataset name, instead."));
          notes.lastChild.className = "warn";
        }
      }
      if (stale.subject) li("Its stored subjects are no longer all in the list: tick the nearest ones below. The stored description stands either way.");
      if (stale.domain) li("Its stored domain is no longer in the list: choose the nearest below. The stored description stands either way.");
      (d.elsewhere || []).forEach(function (r) {
        li("A dataset called " + r.dataset + " already exists at ", r.identifier)
          .appendChild(document.createTextNode(". Depositing here creates a second, separate dataset."));
      });
      if (d.similar && d.similar.project.length) li("Similar to existing project " + d.similar.project.join(", ") + ". Sure this is different?");
      if (d.similar && d.similar.dataset.length) li("Similar to existing dataset " + d.similar.dataset.join(", ") + " in this project. Sure this is different?");
      if (d.exists && d.pending && d.pending.length) li(d.pending.length + " deposit(s) to it are still waiting for promotion.");
      notes.hidden = !notes.children.length;
    }
    function lookup() {
      var strand = val("strand"), project = slug(val("project")), sensitivity = val("sensitivity"),
          state = val("state"), dataset = slug(val("dataset"));
      loadRows(strand);
      if (!(strand && project && sensitivity && state && dataset)) { render(null); return; }
      var mine = ++seq;
      fetch("/deposits/lookup?" + ["strand=" + strand, "project=" + encodeURIComponent(project),
            "sensitivity=" + sensitivity, "state=" + state, "dataset=" + encodeURIComponent(dataset)].join("&"),
            { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (mine === seq) render(d); })
        .catch(function () { if (mine === seq) render(null); });
    }
    function schedule() { clearTimeout(timer); timer = setTimeout(lookup, 250); }
    ["project", "dataset"].forEach(function (id) { $(id).addEventListener("input", schedule); });
    form.addEventListener("change", function (ev) {
      var n = ev.target && ev.target.name;
      if (n === "strand" || n === "sensitivity" || n === "state") schedule();
      if (n === "restricted") restrictedNote.hidden = val("restricted") !== "yes";
    });
    return {
      // What stands in the way of submitting, as a field error, or null.
      blocked: function () {
        if (!dest) return null;
        if (dest.exists || (dest.pending && dest.pending.length)) {
          if (!confirmBox.checked) return { dataset: "This dataset exists. Tick \"Add my files to this dataset\" to go on, or choose another name." };
        } else if (val("restricted") === "yes") {
          return { dataset: "Not deposited: set up the access restriction first, then come back." };
        }
        return null;
      },
      confirm: function () { return !!confirmBox.checked; },
      // The chosen files changed: say again what will happen to them.
      refresh: function () { if (dest) render(dest); },
      manifest: function () { return dest && dest.exists ? dest.manifest : null; },
      pending: function () { return !!(dest && !dest.exists && dest.pending && dest.pending.length); }
    };
  })();

  // ----- errors ---------------------------------------------------------
  function clearErrors() {
    form.querySelectorAll(".field").forEach(function (f) {
      f.classList.remove("invalid");
      var e = f.querySelector(".error"); e.hidden = true; e.textContent = "";
    });
  }
  function showErrors(errors) {
    var first = null;
    Object.keys(errors).forEach(function (name) {
      var f = form.querySelector('.field[data-field="' + name + '"]');
      if (!f) return;
      var d = f.closest("details");
      if (d) d.open = true;
      f.classList.add("invalid");
      var e = f.querySelector(".error"); e.hidden = false; e.textContent = errors[name];
      if (!first) first = f;
    });
    if (first) first.scrollIntoView({ block: "center" });
  }
  function setStatus(text) { $("status").textContent = text; }

  // ----- the three calls ------------------------------------------------
  function metadata() {
    var m = {};
    ["strand", "sensitivity", "state", "project", "dataset", "domain", "version",
     "coverage_start", "coverage_end", "abstract", "license", "creator",
     "source_type", "source_detail", "derived_from", "provenance_activity",
     "provenance_tool", "provenance_repo", "provenance_commit",
     "provenance_description", "provider_other", "spatial_note", "notes"
    ].forEach(function (k) { m[k] = val(k); });
    m.subject = Array.prototype.map.call(form.querySelectorAll('input[name=subject]:checked'), function (c) { return c.value; });
    // r11: domain is a list, primary first; provider and places are lists.
    m.domain = [val("domain")].concat(vals("domain_extra")).filter(function (d, i, a) { return d && a.indexOf(d) === i; });
    m.provider = vals("provider");
    m.spatial = vals("spatial");
    if (destination.confirm()) m.confirm_existing = true;
    return m;
  }
  function putFile(depositId, f) {
    return new Promise(function (resolve, reject) {
      var url = "/deposits/" + depositId + "/files/" + f.member.split("/").map(encodeURIComponent).join("/");
      if (f.noise) url += "?include_noise=1";
      var xhr = new XMLHttpRequest();
      var bar = f.row.querySelector(".bar > i"), state = f.row.querySelector(".state");
      xhr.upload.addEventListener("progress", function (ev) {
        if (ev.lengthComputable) bar.style.width = Math.round(100 * ev.loaded / ev.total) + "%";
      });
      xhr.addEventListener("load", function () {
        var body; try { body = JSON.parse(xhr.responseText); } catch (e) { body = {}; }
        if (xhr.status === 200) {
          bar.style.width = "100%"; f.row.classList.add("done");
          state.textContent = "stored, " + body.bytes + " bytes";
          var mark = outcome(f.member, body);
          if (mark) {
            var m = document.createElement("span"); m.className = "mark " + mark; m.textContent = mark;
            state.appendChild(m);
          }
          resolve(body);
        } else {
          f.row.classList.add("failed");
          state.textContent = (body.detail && (body.detail.problems || body.detail)) || ("failed (" + xhr.status + ")");
          reject(new Error(state.textContent));
        }
      });
      xhr.addEventListener("error", function () { f.row.classList.add("failed"); state.textContent = "connection lost"; reject(new Error("connection lost")); });
      xhr.open("PUT", url);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.send(f.file);
    });
  }
  // Added, updated or unchanged against the existing dataset's manifest
  // (the CLI's own rule: same path, checksum and size is unchanged).
  function outcome(member, stored) {
    var manifest = destination.manifest();
    if (!manifest) return destination.pending() ? null : (dest ? "added" : null);
    var prior = null;
    manifest.forEach(function (e) { if (e.path === member) prior = e; });
    if (!prior) return "added";
    return prior.checksum_sha256 === stored.checksum_sha256 && prior.bytes === stored.bytes ? "unchanged" : "updated";
  }
  function post(url, body) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : null })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; }); });
  }
  function fail(msg) {
    setStatus("");
    var box = $("result"); box.hidden = false; box.className = "result failed";
    box.innerHTML = "<h3>Not deposited</h3><p></p>";
    box.querySelector("p").textContent = msg;
    $("submit").disabled = false;
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    clearErrors();
    $("result").hidden = true; $("warnings").hidden = true;
    var toSend = files.filter(wanted);
    if (!toSend.length) {
      fail(files.some(function (f) { return f.refused; }) ? "None of the chosen files can be deposited: programs, installers, system scripts, shortcuts and Office files with macros are not accepted." : "Choose at least one file first.");
      return;
    }
    var gate = destination.blocked();
    if (gate) { showErrors(gate); fail(gate.dataset); return; }
    $("submit").disabled = true;
    setStatus("Checking the description…");
    post("/deposits", metadata()).then(function (r) {
      if (!r.ok) {
        if (r.status === 422 && r.body.detail && r.body.detail.errors) {
          showErrors(r.body.detail.errors); fail("Some fields need attention; see the messages next to them.");
        } else if (r.status === 409 && r.body.detail && r.body.detail.message) {
          // The service knows more than the page did (the index moved on):
          // show it where the name is and ask for the tick.
          showErrors({ dataset: r.body.detail.message + ". Tick \"Add my files to this dataset\" to go on." });
          $("destination").hidden = false;
          $("destination-existing").hidden = false;
          fail("The dataset already exists; confirm under the dataset name, then deposit again.");
        } else fail(r.body.detail || ("The service refused the request (" + r.status + ")."));
        return;
      }
      var dep = r.body;
      if (dep.warnings && dep.warnings.length) {
        var ul = $("warnings"); ul.hidden = false; ul.innerHTML = "";
        dep.warnings.forEach(function (w) { var li = document.createElement("li"); li.textContent = w; ul.appendChild(li); });
      }
      var i = 0;
      function next() {
        if (i >= toSend.length) return Promise.resolve();
        var f = toSend[i++];
        setStatus("Uploading " + i + " of " + toSend.length + ": " + f.member);
        return putFile(dep.id, f).then(next);
      }
      return next().then(function () {
        setStatus("Writing the dataset record…");
        return post("/deposits/" + dep.id + "/finalise");
      }).then(function (r) {
        if (!r.ok) {
          var d = r.body.detail;
          fail(typeof d === "string" ? d : JSON.stringify(d));
          return;
        }
        setStatus("");
        var box = $("result"); box.hidden = false; box.className = "result";
        var what = r.body.files + " file(s) and the dataset record are in the holding area.";
        if (r.body.merges_with) {
          var n = { added: r.body.added.length, updated: r.body.updated.length, unchanged: r.body.unchanged.length };
          var count = function (k) { return k + " file" + (k === 1 ? "" : "s"); };
          what = count(n.added) + " added to " + r.body.merges_with.split("/").pop() +
            (n.updated ? ", " + n.updated + " replaced" : "") +
            (n.unchanged ? ", " + n.unchanged + " unchanged" : "") +
            ". Description unchanged. The checking step merges them into the dataset within a few minutes.";
        }
        box.innerHTML = "<h3>Deposited</h3><p></p><p>Record: <code></code></p><p><a></a></p>";
        box.querySelector("p").textContent = what;
        box.querySelector("code").textContent = r.body.record_key;
        var a = box.querySelector("a"); a.href = "/deposits/" + dep.id + "/summary"; a.textContent = "View the deposit summary";
        form.querySelectorAll("input, select, textarea, button").forEach(function (el) { el.disabled = true; });
      });
    }).catch(function (e) { fail(e.message || String(e)); });
  });

  updateSlip();
})();
