// Shared by the bench pages: each control registers how its value is read from the page's
// own state, and the test reads them all with benchRead().
window.bench = {readers: {}, files: {}};
window.benchField = function (label, read) { window.bench.readers[label] = read; };
window.benchRead = function () {
  var out = {};
  Object.keys(window.bench.readers).forEach(function (label) {
    try { out[label] = String(window.bench.readers[label]() || ''); } catch (e) { out[label] = 'ERROR ' + e; }
  });
  return out;
};
// a value that only holds when set through an event the page listens to (React's way)
window.benchControlled = function (el, label) {
  var state = '';
  el.addEventListener('input', function () { state = el.value; });
  el.addEventListener('change', function () { state = el.value; });
  window.benchField(label, function () { return state; });
};
