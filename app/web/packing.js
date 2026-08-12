(function (global) {
  "use strict";

  var COLLIDE_ITERATIONS = 4;
  var PADDING = 7;
  var DAMPING = 0.86;
  var RADIUS_EASING = 0.11;

  function BubblePacking(options) {
    options = options || {};
    this.nodes = [];
    this.index = new Map();
    this.width = 1;
    this.height = 1;
    this.running = false;
    this.frame = 0;
    this.drift = options.drift !== false;
    this.energy = 1;
    this._raf = null;
    this._tick = this._tick.bind(this);
  }

  BubblePacking.prototype.resize = function (width, height) {
    var hadSize = this.width > 1 && this.height > 1;
    var sx = hadSize ? width / this.width : 1;
    var sy = hadSize ? height / this.height : 1;

    this.width = Math.max(width, 1);
    this.height = Math.max(height, 1);

    if (hadSize) {
      for (var i = 0; i < this.nodes.length; i++) {
        this.nodes[i].x *= sx;
        this.nodes[i].y *= sy;
      }
    }
    this.energy = 1;
  };

  /* items: [{ id, radius, weight, el }] — weight in 0..1 drives how hard the
     bubble is pulled to the middle, so the heavy hitters own the centre. */
  BubblePacking.prototype.setNodes = function (items) {
    var next = [];
    var nextIndex = new Map();
    var cx = this.width / 2;
    var cy = this.height / 2;

    for (var i = 0; i < items.length; i++) {
      var item = items[i];
      var node = this.index.get(item.id);

      if (!node) {
        var angle = (i / Math.max(items.length, 1)) * Math.PI * 2 + (i % 3) * 0.7;
        var spread = Math.min(this.width, this.height) * (0.12 + 0.22 * (1 - item.weight));
        node = {
          id: item.id,
          x: cx + Math.cos(angle) * spread,
          y: cy + Math.sin(angle) * spread,
          vx: 0,
          vy: 0,
          r: Math.max(item.radius * 0.35, 4),
          renderedSize: -1,
          phase: (i * 2.399963) % (Math.PI * 2)
        };
      }
      if (node.el !== item.el) node.renderedSize = -1;

      node.tr = item.radius;
      node.weight = item.weight;
      node.el = item.el;
      node.mass = Math.max(item.radius * item.radius, 1);

      next.push(node);
      nextIndex.set(item.id, node);
    }

    this.nodes = next;
    this.index = nextIndex;
    this.energy = 1;
  };

  /* Lays the field out synchronously. requestAnimationFrame never fires in a
     background tab, so without this the map would stay unplaced until the tab
     is focused — and it also means the first paint is already settled instead
     of visibly flying apart. */
  BubblePacking.prototype.settle = function (iterations) {
    var drift = this.drift;
    this.drift = false;
    var passes = iterations || 140;
    for (var i = 0; i < passes; i++) {
      for (var j = 0; j < this.nodes.length; j++) {
        var node = this.nodes[j];
        node.r += (node.tr - node.r) * 0.35;
      }
      this.step();
    }
    this.drift = drift;
    this.render();
  };

  BubblePacking.prototype.start = function () {
    if (this.running) return;
    this.running = true;
    this._raf = requestAnimationFrame(this._tick);
  };

  BubblePacking.prototype.stop = function () {
    this.running = false;
    if (this._raf) cancelAnimationFrame(this._raf);
    this._raf = null;
  };

  BubblePacking.prototype.kick = function () {
    this.energy = 1;
  };

  BubblePacking.prototype._tick = function () {
    if (!this.running) return;
    this.frame++;
    this.step();
    this.render();
    this._raf = requestAnimationFrame(this._tick);
  };

  BubblePacking.prototype.step = function () {
    var nodes = this.nodes;
    var n = nodes.length;
    if (!n) return;

    var cx = this.width / 2;
    var cy = this.height / 2;

    /* Under a quadratic pull the cluster settles into an ellipse whose aspect
       is sqrt(gy/gx), so splitting the pull by the squared stage ratio makes
       the field grow into the shape of the stage instead of a round blob in
       the middle of a widescreen monitor. */
    var ratio = Math.pow(Math.min(Math.max(this.height / this.width, 0.2), 2.5), 1.3);
    var gx = 0.0044 * ratio;
    var gy = 0.0044 / ratio;

    var i, j, node;

    for (i = 0; i < n; i++) {
      node = nodes[i];
      node.r += (node.tr - node.r) * RADIUS_EASING;

      var pull = 0.3 + 1.5 * node.weight;
      node.vx += (cx - node.x) * gx * pull;
      node.vy += (cy - node.y) * gy * pull;

      if (this.drift) {
        var t = this.frame * 0.006 + node.phase;
        var amp = 0.05 + 0.09 * (1 - node.weight);
        node.vx += Math.cos(t * 0.83) * amp;
        node.vy += Math.sin(t) * amp;
      }
    }

    for (var pass = 0; pass < COLLIDE_ITERATIONS; pass++) {
      for (i = 0; i < n; i++) {
        var a = nodes[i];
        for (j = i + 1; j < n; j++) {
          var b = nodes[j];
          var dx = b.x - a.x;
          var dy = b.y - a.y;
          var min = a.r + b.r + PADDING;
          var d2 = dx * dx + dy * dy;

          if (d2 >= min * min) continue;

          var d = Math.sqrt(d2);
          if (d < 0.0001) {
            dx = (Math.cos(a.phase) || 1) * 0.5;
            dy = (Math.sin(a.phase) || 1) * 0.5;
            d = 0.7071;
          }

          var overlap = (min - d) / d * 0.5;
          var total = a.mass + b.mass;
          var sa = (b.mass / total) * overlap;
          var sb = (a.mass / total) * overlap;

          a.x -= dx * sa;
          a.y -= dy * sa;
          b.x += dx * sb;
          b.y += dy * sb;
        }
      }
    }

    var margin = 4;
    for (i = 0; i < n; i++) {
      node = nodes[i];
      node.vx *= DAMPING;
      node.vy *= DAMPING;
      node.x += node.vx;
      node.y += node.vy;

      var lo = node.r + margin;
      var hiX = this.width - node.r - margin;
      var hiY = this.height - node.r - margin;

      if (hiX < lo) {
        node.x = this.width / 2;
      } else if (node.x < lo) {
        node.x = lo; node.vx *= -0.28;
      } else if (node.x > hiX) {
        node.x = hiX; node.vx *= -0.28;
      }

      if (hiY < lo) {
        node.y = this.height / 2;
      } else if (node.y < lo) {
        node.y = lo; node.vy *= -0.28;
      } else if (node.y > hiY) {
        node.y = hiY; node.vy *= -0.28;
      }
    }
  };

  BubblePacking.prototype.render = function () {
    for (var i = 0; i < this.nodes.length; i++) {
      var node = this.nodes[i];
      if (!node.el) continue;
      var d = node.r * 2;
      node.el.style.transform =
        "translate3d(" + (node.x - node.r).toFixed(1) + "px," + (node.y - node.r).toFixed(1) + "px,0)";
      if (Math.abs(d - node.renderedSize) > 0.4) {
        node.el.style.width = d.toFixed(1) + "px";
        node.el.style.height = d.toFixed(1) + "px";
        node.el.style.setProperty("--r", node.r.toFixed(1) + "px");
        node.renderedSize = d;
      }
    }
  };

  /* Areas are what the eye compares, so radius scales with sqrt(score) and the
     whole field is normalised to occupy a fixed slice of the stage. */
  function computeRadii(scores, width, height, opts) {
    opts = opts || {};
    var fill = opts.fill || 0.34;
    var minR = opts.minR || 15;
    var maxR = opts.maxR || Math.min(width, height) * 0.28;
    var floor = opts.floor === undefined ? 0.035 : opts.floor;

    var max = 0;
    var i;
    for (i = 0; i < scores.length; i++) max = Math.max(max, scores[i]);
    if (max <= 0) max = 1;

    var shaped = scores.map(function (s) {
      return floor + (1 - floor) * Math.max(s, 0) / max;
    });

    var sum = 0;
    for (i = 0; i < shaped.length; i++) sum += shaped[i];
    if (sum <= 0) sum = 1;

    var area = width * height;
    var k = Math.sqrt((fill * area) / (Math.PI * sum));

    var radii = shaped.map(function (s) {
      return Math.min(Math.max(k * Math.sqrt(s), minR), maxR);
    });

    /* Clamping distorts the budget, so rescale once to land back near it. */
    var used = 0;
    for (i = 0; i < radii.length; i++) used += Math.PI * radii[i] * radii[i];
    if (used > fill * area * 1.02) {
      var shrink = Math.sqrt((fill * area) / used);
      radii = radii.map(function (r) { return Math.max(r * shrink, Math.min(minR, maxR)); });
    }

    return radii;
  }

  global.BubblePacking = BubblePacking;
  global.computeBubbleRadii = computeRadii;
})(window);
