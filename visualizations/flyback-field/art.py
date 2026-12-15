"""Procedural orthographic studio illustration. Dimensions below are illustration units."""
import math

PROJECTION = (.91, -.52, .245, .40, .95)


def project(x, y, z):
    a, b, c, d, vertical = PROJECTION
    return a * x + b * z, c * x + d * z - vertical * y


def path_xy(points, close=False):
    value = "M" + " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    return value + ("Z" if close else "")


def outline(points, y):
    return path_xy([project(x, y, z) for x, z in points], True)


def path(d, fill="none", stroke="none", width=1, extra=""):
    return f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" {extra}/>'


def prism(poly, top, bottom, surface="capTop", bevel=2):
    parts = [path(outline(poly, bottom), "#10131d")]
    for i, (x, z) in enumerate(poly):
        xx, zz = poly[(i + 1) % len(poly)]
        face = (xx - x) * .91 + (zz - z) * -.52
        # Positive normal toward the observer in the chosen polygon winding.
        if face < 0:
            points = [project(x, top, z), project(xx, top, zz),
                      project(xx, bottom, zz), project(x, bottom, z)]
            length = math.hypot(xx-x, zz-z)
            light = max(0., min(1., (.78*(z-zz)+.52*(x-xx))/length))
            color = "#%02x%02x%02x" % (round(33+28*light),round(41+28*light),round(57+29*light))
            parts.append(path(path_xy(points, True), color, color, .4))
            a, b = project(x, top - bevel, z), project(xx, top - bevel, zz)
            parts.append(path(path_xy([a, b]), stroke="#adb5c6", width=1.05, extra='opacity=".46"'))
    parts.append(path(outline(poly, top), f"url(#{surface})", "#798398", .85))
    return "".join(parts)


def rounded_plate(width, depth, radius=18):
    # A rounded, shouldered PQ shell outline catches a narrow studio rim light.
    result = []
    for cx, cz, start in ((width-radius, depth-radius, 0), (-width+radius,depth-radius,90),
                          (-width+radius,-depth+radius,180), (width-radius,-depth+radius,270)):
        for i in range(6):
            angle = math.radians(start + i * 18)
            result.append((cx + radius * math.cos(angle), cz + radius * math.sin(angle)))
    return result


def ring(y, radius, front_only=False):
    if front_only:
        angles = [math.radians(-30 + u * 180 / 80) for u in range(81)]
    else:
        angles = [math.tau * u / 128 for u in range(129)]
    return path_xy([project(radius * math.cos(a), y, radius * .82 * math.sin(a)) for a in angles])


def bobbin_lip(y, radius):
    return (path(ring(y - 3, radius + 1), stroke="#080c15", width=8)
            + path(ring(y, radius), stroke="url(#bobbin)", width=6)
            + path(ring(y + .9, radius), stroke="#9aa4b4", width=1, extra='opacity=".55"'))


def leads():
    return """<g fill="none" stroke-linecap="round">
    <path d="M-70,-40 Q-108,-54 -128,-45 L-156,-45 M-73,42 Q-113,66 -129,59 L-156,59" stroke="#361910" stroke-width="8"/>
    <path d="M-70,-40 Q-108,-54 -128,-45 L-156,-45 M-73,42 Q-113,66 -129,59 L-156,59" stroke="url(#copperWire)" stroke-width="5"/>
    <path d="M68,-18 Q109,-36 125,-35 L156,-35 M70,26 Q108,50 130,50 L156,50" stroke="#163741" stroke-width="8"/>
    <path d="M68,-18 Q109,-36 125,-35 L156,-35 M70,26 Q108,50 130,50 L156,50" stroke="url(#silverWire)" stroke-width="5"/>
    </g>"""


def transformer():
    plate = rounded_plate(122, 78, 26)
    parts = [leads(), prism(plate, -78, -101)]
    # The open front exposes the central bobbin and the shared center leg.
    back_leg = [(-115,-55),(-85,-68),(-72,-52),(-83,48),(-107,48),(-119,31)]
    parts.append(prism(back_leg, 77, -77))
    far_leg = [(83,-65),(111,-53),(119,-24),(114,20),(91,16),(81,-24)]
    parts.append(prism(far_leg,77,-77))
    parts.append(bobbin_lip(-62, 101))
    for i in range(27):
        y = -58 + i * 4.35
        metal = "copperWire" if i < 9 or i >= 20 else "silverWire" if i < 17 else "auxWire"
        parts.append(path(ring(y, 94), stroke="#12101a", width=5.85))
        parts.append(path(ring(y + .55, 94), stroke=f"url(#{metal})", width=4.2))
        parts.append(path(ring(y + 1.6, 94, True), stroke=f"url(#{metal}Glint)", width=.85))
        if i in (8,16,19):
            parts.append(path(ring(y+2.3,95), stroke="#27202a", width=1.7))
    # Ribbon highlights follow the front of each illustrated winding pack.
    for group,indices,color in (("priSkin",(1,3,6,8,20,22,25),"#ffc28a"),
                                ("secSkin",(9,11,13,15,16),"#91fff1"),
                                ("auxSkin",(17,19),"#e0c4ff")):
        parts.append(f'<g id="{group}" fill="none" opacity="0">')
        for i in indices:
            trace=ring(-57+i*4.35,94,True)
            parts.append(path(trace,stroke=color,width=5.5,extra='opacity=".20"'))
            parts.append(path(trace,stroke=color,width=1.7))
        parts.append('</g>')
    parts.append(bobbin_lip(60, 100))
    parts.append(prism(plate, 103, 77))
    # Etching and narrow facets appear on the same plane as the lid.
    a,b,c,d,v = PROJECTION
    parts.append(f'<g transform="matrix({a} {c} {b} {d} 0 {-103*v})">')
    for x in range(-55, 65, 5):
        parts.append(path(f"M{x},-59l-16,22",stroke="#90a3b6",width=1.7,extra='opacity=".32"'))
    parts.append('<path d="M-65,-17h134" stroke="#a6b4ba" opacity=".48"/>')
    parts.append('<text id="coreEtch" x="-65" y="10" font-family="Bahnschrift,Arial,sans-serif" font-size="24" letter-spacing="3" font-weight="600" fill="#c3cbd2">PQ32/30</text>')
    parts.append('<text x="-64" y="32" font-family="Consolas,monospace" font-size="11" letter-spacing="1.8" fill="#a4aebc">T1   /   FERRITE</text></g>')
    parts.append(path(outline(rounded_plate(116,72,23),103.3),stroke="#9fa9ba",width=.6,extra='opacity=".56"'))
    return "".join(parts)


def stars():
    from random import Random
    random = Random(92)
    return "".join(f'<circle cx="{random.uniform(5,935):.1f}" cy="{random.uniform(5,428):.1f}" r="{random.choice((.55,.75,1.1))}" opacity="{random.uniform(.15,.52):.2f}"/>' for _ in range(85))


def scene(template):
    floor=[]
    for n in range(-12,13):
        floor.append(f'<path d="M{n*14} 34L{n*41-82} 175M-296 {75+n*12}l592 -56"/>')
    return template.replace("<!--TRANSFORMER-->",transformer()).replace("<!--STARS-->",stars()).replace("<!--FLOOR-->","".join(floor))
