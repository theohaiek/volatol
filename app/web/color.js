(function (global) {
  "use strict";

  function srgbToLinear(c) {
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }

  function linearToSrgb(c) {
    return c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055;
  }

  function hexToRgb(hex) {
    var h = hex.replace("#", "");
    return [
      parseInt(h.slice(0, 2), 16) / 255,
      parseInt(h.slice(2, 4), 16) / 255,
      parseInt(h.slice(4, 6), 16) / 255
    ];
  }

  function rgbToOklab(rgb) {
    var r = srgbToLinear(rgb[0]);
    var g = srgbToLinear(rgb[1]);
    var b = srgbToLinear(rgb[2]);

    var l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    var m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    var s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);

    return [
      0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
      1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
      0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s
    ];
  }

  function oklabToRgb(lab) {
    var l_ = lab[0] + 0.3963377774 * lab[1] + 0.2158037573 * lab[2];
    var m_ = lab[0] - 0.1055613458 * lab[1] - 0.0638541728 * lab[2];
    var s_ = lab[0] - 0.0894841775 * lab[1] - 1.291485548 * lab[2];

    var l = l_ * l_ * l_;
    var m = m_ * m_ * m_;
    var s = s_ * s_ * s_;

    return [
      linearToSrgb(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
      linearToSrgb(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
      linearToSrgb(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s)
    ];
  }

  function labToLch(lab) {
    var c = Math.sqrt(lab[1] * lab[1] + lab[2] * lab[2]);
    var h = (Math.atan2(lab[2], lab[1]) * 180) / Math.PI;
    if (h < 0) h += 360;
    return [lab[0], c, h];
  }

  function lchToLab(lch) {
    var rad = (lch[2] * Math.PI) / 180;
    return [lch[0], Math.cos(rad) * lch[1], Math.sin(rad) * lch[1]];
  }

  function clamp01(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

  function lchToCss(lch, alpha) {
    var rgb = oklabToRgb(lchToLab(lch));
    var r = Math.round(clamp01(rgb[0]) * 255);
    var g = Math.round(clamp01(rgb[1]) * 255);
    var b = Math.round(clamp01(rgb[2]) * 255);
    if (alpha === undefined || alpha >= 1) {
      return "rgb(" + r + " " + g + " " + b + ")";
    }
    return "rgb(" + r + " " + g + " " + b + " / " + alpha + ")";
  }

  /* Cool (calm) to hot (violent). Interpolated in OkLCh so the ramp keeps
     perceptual lightness steady instead of muddying through grey. */
  var STOPS = ["#25c9a2", "#22b3d6", "#4184ef", "#8b5cf6", "#e5479c", "#f2ae3a"];

  var RAMP = STOPS.map(function (hex) { return labToLch(rgbToOklab(hexToRgb(hex))); });

  function sampleRamp(t) {
    t = clamp01(t);
    var span = RAMP.length - 1;
    var pos = t * span;
    var i = Math.min(Math.floor(pos), span - 1);
    var f = pos - i;
    f = f * f * (3 - 2 * f);

    var a = RAMP[i];
    var b = RAMP[i + 1];

    var dh = b[2] - a[2];
    if (dh > 180) dh -= 360;
    if (dh < -180) dh += 360;

    var h = a[2] + dh * f;
    if (h < 0) h += 360;
    if (h >= 360) h -= 360;

    return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, h];
  }

  /* Every colour a bubble needs, derived from one ramp sample so the fill,
     the rim and the glow can never drift out of sync. */
  function bubblePalette(t) {
    var lch = sampleRamp(t);
    var L = lch[0];
    var C = lch[1];
    var h = lch[2];

    return {
      base: lchToCss([L * 0.62, C * 0.95, h]),
      hi: lchToCss([Math.min(L * 0.99 + 0.06, 0.97), C * 0.8, h]),
      deep: lchToCss([L * 0.3, C * 0.72, h]),
      rim: lchToCss([Math.min(L + 0.12, 0.98), C * 0.55, h], 0.5),
      rimHi: lchToCss([Math.min(L + 0.16, 0.99), C * 0.5, h], 0.85),
      glow: lchToCss([L * 0.78, C, h], 0.24),
      glowHi: lchToCss([L * 0.85, C, h], 0.42),
      text: lchToCss([Math.min(L + 0.14, 0.95), C * 0.9, h]),
      pure: lchToCss(lch)
    };
  }

  function rampGradient(steps) {
    var n = steps || 12;
    var parts = [];
    for (var i = 0; i < n; i++) {
      var t = i / (n - 1);
      parts.push(lchToCss(sampleRamp(t)) + " " + Math.round(t * 100) + "%");
    }
    return "linear-gradient(90deg, " + parts.join(", ") + ")";
  }

  global.VolatolColor = {
    sample: sampleRamp,
    bubblePalette: bubblePalette,
    rampGradient: rampGradient,
    toCss: lchToCss
  };
})(window);
