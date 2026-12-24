// Fixed standalone script: no user data, no network/storage, no HTML insertion.
// The accompanying regression test verifies this exact UTF-8 CSP hash.
export const READER_SEARCH_SCRIPT = String.raw`(function () {
  'use strict';
  var tools = document.getElementById('offline-filters');
  var query = document.getElementById('offline-query');
  var failedOnly = document.getElementById('offline-failures');
  var reset = document.getElementById('offline-reset');
  var visibleCount = document.getElementById('offline-visible-count');
  var empty = document.getElementById('offline-empty');
  function normalize(text) { return text.normalize('NFKC').toLowerCase(); }
  var rows = Array.from(document.querySelectorAll('#reader-entries > article')).map(function (article, i) {
    return { article: article, item: document.getElementById('toc-' + (i + 1)),
      failed: article.getAttribute('data-failed') === 'true',
      text: normalize(Array.from(article.querySelectorAll('[data-search-text]')).map(function (node) { return node.textContent; }).join(' ')) };
  });
  function filter() {
    var terms = normalize(query.value).trim().split(/\s+/).filter(Boolean);
    var visible = 0;
    rows.forEach(function (row) {
      var show = (!failedOnly.checked || row.failed) && terms.every(function (term) { return row.text.indexOf(term) !== -1; });
      row.article.hidden = row.item.hidden = !show;
      if (show) ++visible;
    });
    visibleCount.textContent = String(visible);
    empty.hidden = visible !== 0;
  }
  query.addEventListener('input', filter);
  failedOnly.addEventListener('change', filter);
  reset.addEventListener('click', function () {
    query.value = '';
    failedOnly.checked = false;
    filter();
    query.focus();
  });
  window.addEventListener('pageshow', filter);
  filter();
  tools.hidden = false;
}());`
export const READER_SEARCH_SCRIPT_HASH = 'sha256-mMPioDPOXLEbUqcnV0D0ZK/2AKfhObV0Rf4rEmk7EIc='
