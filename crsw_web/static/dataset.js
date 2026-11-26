// The dataset page: "View" beside a text file or a table. The first time
// one is opened, the top of the file is fetched and shown in place of
// the link to its preview page. If that fails, or no script runs at
// all, the link is still there.
(function () {
  "use strict";
  document.querySelectorAll("details[data-preview]").forEach(function (box) {
    box.addEventListener("toggle", function () {
      if (!box.open || box.dataset.loaded) { return; }
      box.dataset.loaded = "1";
      fetch(box.dataset.preview, { credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) { throw new Error(String(r.status)); }
          return r.text();
        })
        .then(function (html) { box.querySelector(".preview").innerHTML = html; })
        .catch(function () { delete box.dataset.loaded; });
    });
  });
}());
