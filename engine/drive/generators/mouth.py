"""Generate an Unreal Custom node or GLSL mouth function from facial measurements.
The emitter needs only Python's standard library. Preview is a separate utility.
"""
import argparse
import json
import math
import re
from pathlib import Path
from string import Template


def _float(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Nonfinite mouth measurement")
    s = f"{value:.10f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


def _vec(values):
    return f"vec{len(values)}(" + ", ".join(map(_float, values)) + ")"


def shader(parameters, size=None):
    """Return a function to insert above fragment(). Size is the partition pixel frame."""
    if isinstance(parameters, (str, Path)):
        path = Path(parameters)
        parameters = json.loads(path.read_text(encoding="utf-8-sig"))
        if size is None:
            meta = json.loads((path.parent / "layers" / "manifest.json").read_text(encoding="utf-8-sig"))
            box = meta["viewBox"]
            if box[:2] != [-.5, -.5] or box[2] != box[3]:
                raise ValueError("Expected a square pixel-centred viewBox")
            size = box[2]
    if size is None or not float(size) > 0:
        raise ValueError("Pass the partition sample frame size when using a parameters dict")
    m = parameters["mouth"]
    a, b, y = m["poly"]
    if m["span"] <= 0 or m["width"] <= 0 or len(m["rgb"]) != 3:
        raise ValueError("Missing mouth stroke")
    return _SOURCE.substitute(
        frame=_float(size), center=_vec((m["mid"] + .5, y + .5)),
        span=_float(m["span"]), thickness=_float(m["width"]),
        curve=_float(a * .25), tilt=_float(b * .5),
        ink=_vec([round(c) / 255. for c in m["rgb"]]),
    )


def hlsl(parameters, size=None):
    """Return only the body of a UE pixel-stage Custom node, output CMOT Float3.
    Inputs: UV(float2), Skin(float3), Jaw, Smile, AIU(float3), E, O.
    UV is glTF TEXCOORD_1, Skin and the returned colour are both sRGB.
    """
    text = shader(parameters, size)
    body = text.split("{", 1)[1].rsplit("}", 1)[0]
    names = {
        "uv": "UV", "skin": "Skin", "jaw": "Jaw", "smile": "Smile",
        "aiue": "float4(AIU, E)", "vowel_o": "O", "o": "weight_o",
        "vec2": "float2", "vec3": "float3", "vec4": "float4",
        "mix": "lerp", "inversesqrt": "rsqrt",
    }
    body = re.sub(r"\b\w+\b", lambda match: names.get(match[0], match[0]), body)
    return (
        "// UE Custom / Float3, pixel stage. UV = TextureCoordinate 1.\n"
        "// Skin and result are sRGB. Do not include the static mouth layer.\n"
        + "\n".join(line.removeprefix("    ") for line in body.strip("\n").splitlines()) + "\n"
    )


_SOURCE = Template(r"""
// UV in glTF TEXCOORD_1, Y down. Colours entering and leaving are sRGB.
// Do not draw the baked mouth layer underneath this function.
vec3 draw_mouth(vec2 uv, vec3 skin, float jaw, float smile, vec4 aiue, float vowel_o) {
    vec2 p = uv * $frame - $center;
    float span_m = $span;
    float pen = $thickness;
    vec3 ink = $ink;
    // Compute derivatives in uniform control flow, before the coarse bounds test.
    vec2 footprint = fwidth(p);
    float aa = max(0.08, 0.51 * max(footprint.x, footprint.y));
    if (abs(p.x) > 0.83 * span_m + aa || abs(p.y) > 0.90 * span_m + aa) {
        return skin;
    }

    // Blend parameters first. Only one opening, one upper tooth band and
    // one tongue are rasterised, even when several phonemes overlap.
    vec4 v = clamp(aiue, 0.0, 1.0);
    float o = clamp(vowel_o, 0.0, 1.0);
    float total = dot(v, vec4(1.0, 1.0, 1.0, 1.0)) + o;
    float norm_m = 1.0 / max(1.0, total);
    v *= norm_m;
    o *= norm_m;
    float rest = max(0.0, 1.0 - total);
    float j = clamp(jaw, 0.0, 1.0);
    float happy = clamp(smile, 0.0, 1.0);
    float sad = clamp(-smile, 0.0, 1.0);
    float pucker = o + v.z;
    float width_m = dot(v, vec4(0.864, 1.127, 0.367, 1.032)) + 0.464 * o + rest * (1.0 - 0.069 * j);
    width_m *= 1.0 + 0.104 * happy - 0.061 * sad;
    float rx = 0.5 * span_m * width_m;
    float height_m = dot(v, vec4(0.564, 0.137, 0.172, 0.338)) + 0.418 * o;
    float h = 0.5 * span_m * (height_m * (1.0 + 0.134 * j) + rest * 0.53 * j);
    float softness = dot(v, vec4(0.53, 0.24, 0.82, 0.34)) + 0.975 * o + rest * 0.49;
    float reveal = smoothstep(0.0, 1.16 * pen, h);

    // Closed lips exactly follow the measured quadratic. The upper and
    // lower boundaries share a centreline. Rounded vowels soften both tips.
    float t = clamp(p.x / rx, -1.0, 1.0);
    float t2 = t * t;
    float q = max(0.0, 1.0 - t2);
    float root_q = sqrt(q);
    float lift = (0.275 * sad - 0.089 * happy) * (1.0 - 0.78 * pucker - 0.093 * v.y);
    float bend = $curve * rest + span_m * dot(v, vec4(-0.152, -0.114, -0.008, -0.137));
    bend += span_m * lift;
    float y_mid = h * (0.475 + 0.106 * pucker) - span_m * (0.105 * sad + 0.026 * happy) * (1.0 - 0.67 * pucker);
    float slope = $tilt * width_m;
    float curve_y = y_mid + t * (slope + t * bend);
    float dy = p.y - curve_y;
    // The opening has half-height h * ((1-softness)q + softness*sqrt(q)).
    // An implicit ellipse plus a parabolic offset keeps finite gradients
    // through both vertical tangents, including very round O and U.
    float oval = h * softness;
    float bow = h - oval;
    float tx = p.x / rx;
    float sy = max(0.0, abs(dy) - bow * (1.0 - tx * tx));
    float radial = length(vec2(oval * tx, sy));
    float gx = (oval * oval * tx + sy * (2.0 * bow * tx - sign(dy) * (2.0 * t * bend + slope))) / rx;
    float grad_sq = (gx * gx + sy * sy) / max(0.00001, radial * radial);
    float normal_m = mix(1.0, inversesqrt(max(grad_sq, 0.005)), reveal);
    float d = max((radial - oval) * normal_m, abs(p.x) - rx);

    // The mouth ribbon uses 90 points. Match the short linear end segments of its ribbon.
    float closed_pen = pen * min((0.65 + 0.32 * t2) * sqrt(root_q), 19.528 * (1.0 - abs(t)));
    float open_pen = pen * (0.53 + 0.095 * t2 - 0.085 * pucker);
    float slim = 1.0 - smoothstep(0.078, 0.218, h / rx);
    open_pen *= 1.0 - 0.976 * slim * (1.0 - smoothstep(0.0, 0.038, 1.0 - abs(t)));
    float stroke = mix(closed_pen, open_pen, reveal);
    float shadow_y = max(0.0, abs(dy - 0.5 * stroke) - bow * (1.0 - tx * tx));
    float shadow_d = max((length(vec2(oval * tx, shadow_y)) - oval) * normal_m, abs(p.x) - rx);
    float shadow = 1.0 - smoothstep(-aa, aa, shadow_d - 0.80 * stroke);
    vec3 result_m = mix(skin, ink, 0.11 * shadow);
    float outline = 1.0 - smoothstep(-aa, aa, d - 0.50 * stroke);
    float inner = 1.0 - smoothstep(-aa, aa, d + 0.50 * stroke);
    result_m = mix(result_m, ink * (1.0 - 0.278 * reveal), outline);
    if (inner * reveal <= 0.0) {
        return result_m;
    }

    // A single cel shade under the upper lip, a softly rounded tongue and
    // an unbroken ivory incisor band, all clipped to the same opening.
    float from_top = p.y - y_mid + h;
    float depth = clamp(from_top / max(2.0 * h, 0.01), 0.0, 1.0);
    vec3 cavity = mix(ink * vec3(0.495, 0.42, 0.47), ink * vec3(0.82, 0.71, 0.76), depth);
    float tooth_ratio = dot(v, vec4(0.139, 0.66, 0.014, 0.277)) + 0.022 * o + rest * 0.158;
    float tooth_y = 2.0 * h * tooth_ratio + t * slope + t2 * (bend + (0.28 - 1.60 * max(0.0, tooth_ratio - 0.14)) * h);
    float band_y = from_top - tooth_y;
    float under = 1.0 - smoothstep(-aa, aa, band_y - h * 0.117);
    cavity *= 1.0 - 0.154 * under;
    float tongue_y = h * (1.102 + 0.107 * pucker + 0.37 * v.y + 0.766 * t2 - 0.044 * t);
    float tongue = smoothstep(-aa, aa, from_top - tongue_y);
    vec3 tongue_color = mix(ink, vec3(1.0, 0.748, 0.683), 0.275 + 0.35 * depth);
    float gloss_d = length(vec2(p.x - rx * 0.24, (from_top - tongue_y - h * 0.165) * 2.55));
    float gloss = 1.0 - smoothstep(-aa, aa, gloss_d - min(0.162 * rx, 0.27 * h));
    tongue_color = mix(tongue_color, vec3(1.0, 0.878, 0.803), 0.36 * gloss);
    cavity = mix(cavity, tongue_color, tongue);
    float enamel = (1.0 - smoothstep(-aa, aa, band_y)) * smoothstep(0.028, 0.106, tooth_ratio);
    vec3 ivory = mix(vec3(1.0, 0.977, 0.948), ink, 0.118 * (1.0 - smoothstep(0.0, 0.118 * h + 0.01, from_top)));
    cavity = mix(cavity, ivory, enamel);
    return mix(result_m, cavity, reveal * inner);
}
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parameters", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--size", type=int)
    parser.add_argument("--ue", action="store_true", help="Emit an Unreal Custom node body")
    args = parser.parse_args()
    emit = hlsl if args.ue or args.out.suffix.lower() in {".hlsl", ".ush", ".usf"} else shader
    args.out.write_bytes(emit(args.parameters, args.size).encode("utf-8"))

