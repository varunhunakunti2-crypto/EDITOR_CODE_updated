"""Verify the new design API, prompt builder, whole-room mode and placement.

Runs in-process with a stubbed image pipeline, so no 30-60 s diffusion or API
keys are needed. Run from the project folder while the Flask server may or may
not be running:  python tests/backend_check.py
"""
import atexit
import base64
import io
import json
import os
import sys
import uuid
from types import SimpleNamespace

from PIL import Image, ImageDraw
from sqlalchemy import inspect

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except AttributeError:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as web
from database import db, User, Design, upgrade_schema
from masking import build_custom_mask, build_mask, parse_coords
from prompt_builder import build_prompt

PASS, FAIL = [], []


def check(label, ok, detail=''):
    (PASS if ok else FAIL).append(label)
    print(('PASS ' if ok else 'FAIL ') + label +
          ((' | ' + str(detail)) if detail else ''), flush=True)


class FakePipeline:
    """Stand-in for Stable Diffusion: returns the input image unchanged."""
    last_prompt = None

    def __call__(self, prompt, image, mask_image, **kwargs):
        FakePipeline.last_prompt = prompt
        if 'paint red' in prompt:
            return SimpleNamespace(images=[Image.new('RGB', image.size, (255, 0, 0))])
        return SimpleNamespace(images=[image.copy()])


web.get_pipe = lambda: FakePipeline()
web.app.config['TESTING'] = True
client = web.app.test_client()


def login_as(user_id):
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user_id)
        sess['_fresh'] = True


def room_bytes():
    buf = io.BytesIO()
    Image.new('RGB', (640, 480), (232, 228, 222)).save(buf, 'JPEG')
    return buf.getvalue()


def painted_png_data(box=(100, 100, 379, 379), blank=False, jpeg=False):
    """Build the PNG data URL a browser paint canvas would post."""
    image = Image.new('L', (512, 512), 0)
    if not blank:
        ImageDraw.Draw(image).rectangle(box, fill=255)
    buf = io.BytesIO()
    image.convert('RGB').save(buf, 'JPEG' if jpeg else 'PNG')
    prefix = 'image/jpeg' if jpeg else 'image/png'
    return ('data:%s;base64,' % prefix) + base64.b64encode(buf.getvalue()).decode('ascii')


IMAGE = room_bytes()
PAINTED_PNG = painted_png_data()
OVERLAYS, DESIGN_IDS, DESIGN_FILES = [], [], []
suffix = uuid.uuid4().hex[:8]
created_usernames = []

FOLDERS = ('input', 'mask', 'output')


def mask_is_exact(mask, box):
    """Check a PNG mask: white only inside ``box`` (inclusive), black outside."""
    if mask.format != 'PNG':
        return False
    gray = mask.convert('L')
    pixels = gray.load()
    width, height = gray.size
    x1, y1, x2, y2 = box
    for y in range(height):
        for x in range(width):
            inside = x1 <= x <= x2 and y1 <= y <= y2
            value = pixels[x, y]
            if inside and value < 250:
                return False
            if not inside and value > 5:
                return False
    return True


def cleanup():
    """Always remove this script's users, designs and uploaded files."""
    files = list(DESIGN_FILES)
    with web.app.app_context():
        rows = Design.query.filter(Design.id.in_([i for i in DESIGN_IDS if i])).all()
        files += [(r.input_image, r.mask_image, r.output_image) for r in rows]
        db.session.query(Design).filter(Design.id.in_([r.id for r in rows])).delete(
            synchronize_session=False)
        db.session.query(User).filter(User.username.in_(created_usernames)).delete(
            synchronize_session=False)
        db.session.commit()
    for triple in files:
        for folder, filename in zip(FOLDERS, triple):
            for base in (os.path.join(ROOT, 'uploads'),
                         os.path.join(ROOT, 'static', 'uploads')):
                try:
                    os.remove(os.path.join(base, folder, filename))
                except OSError:
                    pass
    for path in OVERLAYS:
        try:
            os.remove(path)
        except OSError:
            pass


atexit.register(cleanup)

with web.app.app_context():
    ids = {}
    for role in ('customer', 'other', 'admin'):
        username = 'api_test_%s_%s' % (role, suffix)
        created_usernames.append(username)
        user = User(username=username, email=username + '@t.local',
                    password='unused', role=role)
        db.session.add(user)
        db.session.flush()
        ids[role] = user.id
    db.session.commit()

# --- schema upgrades are idempotent ---------------------------------------
with web.app.app_context():
    before_columns = [c['name'] for c in inspect(db.engine).get_columns('design')]
    before_count = Design.query.count()
    upgrade_schema()
    upgrade_schema()
    after_columns = [c['name'] for c in inspect(db.engine).get_columns('design')]
    after_count = Design.query.count()
check('upgrade_schema is idempotent',
      before_columns == after_columns and before_count == after_count
      and 'mask_coords' in after_columns,
      (before_count, after_count, 'mask_coords' in after_columns))

# --- prompt builder -------------------------------------------------------
full = build_prompt('a walnut bookshelf', room_type='living_room', style='modern',
                    budget='₹50,000', preferences='pet friendly',
                    width_m=5.25, length_m=6.5, height_m=2.8)
check('prompt includes every field', all(part in full for part in (
    'walnut bookshelf', 'living room', 'modern', '₹50,000',
    'pet friendly', '5.25 m', '6.50 m', '2.80 m')), full)
check('whole-room prompt differs',
      'Redesign the entire visible room' in build_prompt('a cosy sofa', whole_room=True))
check('bare prompt stays short', build_prompt('a lamp') == 'a lamp.')
try:
    build_prompt('')
    check('empty prompt rejected', False)
except ValueError:
    check('empty prompt rejected', True)

# --- custom mask helpers ---------------------------------------------------
check('custom position is registered',
      'custom' in web.masking.POSITIONS and
      web.masking.normalize_position(' CUSTOM ') == 'custom' and
      web.masking.LABELS['custom'] == 'Custom area')
check('valid coords parse to fractions',
      parse_coords(' 25, 25, 75, 75 ') == (0.25, 0.25, 0.75, 0.75),
      parse_coords(' 25, 25, 75, 75 '))
check('parsed tuple is accepted again',
      parse_coords(parse_coords('25,25,75,75')) == (0.25, 0.25, 0.75, 0.75))
check('normalized 0-1 string parses like percentages',
      parse_coords('0.25,0.25,0.75,0.75') == (0.25, 0.25, 0.75, 0.75),
      parse_coords('0.25,0.25,0.75,0.75'))
for label, value in [
    ('missing', None), ('empty', ''), ('partial', '25,25,75'),
    ('non numeric', 'a,25,75,75'), ('out of bounds', '-1,25,75,75'),
    ('above bounds', '25,25,175,75'), ('reversed', '75,25,25,75'),
    ('too small', '10,10,15,15'), ('too large', '2,2,98,98'),
]:
    check('coords rejected: ' + label, parse_coords(value) is None, value)

custom_mask = build_custom_mask('25,25,75,75', (512, 512))
check('custom mask has white box at coords',
      custom_mask.convert('L').getbbox() == (128, 128, 384, 384),
      custom_mask.convert('L').getbbox())
fallback = build_custom_mask('10,10,15,15', (512, 512))
check('invalid custom mask falls back to centre',
      fallback.tobytes() == build_mask('middle_center', (512, 512)).tobytes())

# --- freehand PNG mask helpers --------------------------------------------
check('painted position is registered',
      web.masking.PAINTED_POSITION == 'painted' and
      web.masking.normalize_position(' PAINTED ') == 'painted' and
      web.masking.LABELS['painted'] == 'Paint area')
painted_mask = web.masking.build_painted_mask(PAINTED_PNG, (512, 512))
check('painted PNG decodes to a binary mask', bool(painted_mask) and
      painted_mask.mode == 'RGB' and
      painted_mask.convert('L').getbbox() == (100, 100, 380, 380),
      painted_mask.convert('L').getbbox() if painted_mask else None)
if painted_mask:
    extrema = painted_mask.convert('L').getextrema()
    check('painted PNG is thresholded black/white', extrema == (0, 255), extrema)
for label, data in [('empty', ''), ('corrupt', 'not-a-png'),
                    ('blank PNG', painted_png_data(blank=True)),
                    ('JPEG data URL', painted_png_data(jpeg=True))]:
    check('painted PNG rejected: ' + label,
          web.masking.build_painted_mask(data, (512, 512)) is None, repr(data)[:60])

# --- /api/analyze-room ----------------------------------------------------
anon = web.app.test_client()
check('analyze-room requires login',
      anon.post('/api/analyze-room', data={'image': (io.BytesIO(IMAGE), 'room.jpg')},
                content_type='multipart/form-data').status_code == 302)

login_as(ids['customer'])
res = client.post('/api/analyze-room', data={
    'image': (io.BytesIO(IMAGE), 'room.jpg'), 'reference_pixels': '200',
}, content_type='multipart/form-data')
try:
    data = json.loads(res.data)
except ValueError:
    data = {}
check('analyze-room returns 200 JSON', res.status_code == 200 and 'width_m' in data,
      (res.status_code, data))
check('analyze-room dimensions plausible',
      1 < data.get('width_m', 0) < 20 and 1.5 < data.get('height_m', 0) < 8
      and 0.5 < data.get('length_m', 0) < 40,
      [data.get(k) for k in ('width_m', 'length_m', 'height_m')])
overlay_name = os.path.basename(data.get('overlay_url', ''))
overlay_path = os.path.join(ROOT, 'static', 'uploads', 'analysis', overlay_name)
OVERLAYS.append(overlay_path)
check('analyze-room overlay written',
      bool(overlay_name) and os.path.isfile(overlay_path) and
      os.path.getsize(overlay_path) > 1000, overlay_url if (overlay_url := data.get('overlay_url')) else '')

res = client.post('/api/analyze-room', data={
    'image': (io.BytesIO(b'not an image'), 'bad.txt')},
    content_type='multipart/form-data')
check('analyze-room rejects invalid file', res.status_code == 400, res.status_code)
res = client.post('/api/analyze-room', data={}, content_type='multipart/form-data')
check('analyze-room rejects missing image', res.status_code == 400, res.status_code)

# --- /design form ---------------------------------------------------------
res = client.get('/design')
html = res.get_data(as_text=True)
check('design form exposes new fields', res.status_code == 200 and all(
    text in html for text in ('name="room_type"', 'name="style"', 'name="budget"',
                              'name="preferences"', 'name="width_m"', 'name="length_m"',
                              'name="height_m"', 'name="detection_notes"',
                              'value="whole"', 'value="custom"', 'value="painted"',
                              'Custom area', 'Paint area',
                              'type="hidden" id="mask_coords"', 'id="regionCanvas"',
                              'id="clearRegion"', 'id="paintCanvas"',
                              'name="painted_mask"', 'id="brushSize"',
                              'id="eraserMode"', 'id="clearPaint"',
                              'JS/region_mask.js', 'JS/freehand_mask.js',
                              'api/analyze-room')))

res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'room.jpg'),
    'prompt': 'a walnut bookshelf', 'position': 'top_left', 'mode': 'zone',
    'room_type': 'living_room', 'style': 'modern', 'budget': '₹50,000',
    'preferences': 'pet friendly, warm colours',
    'width_m': '5.25', 'length_m': '6.5', 'height_m': '2.8',
    'detection_notes': 'Confidence: high. Walls detected.',
}, content_type='multipart/form-data')
check('design POST redirects to result', res.status_code == 302 and '/design/' in
      (res.headers.get('Location') or ''), (res.status_code, res.headers.get('Location')))

with web.app.app_context():
    d = Design.query.filter_by(prompt='a walnut bookshelf').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(d.id if d else None)
    if d:
        DESIGN_FILES.append((d.input_image, d.mask_image, d.output_image))
    row = (d.room_type, d.style, d.budget, d.preferences, d.width_m, d.length_m,
           d.height_m, d.detection_notes, d.position) if d else None
check('design row has all new fields', row == (
    'living_room', 'modern', '₹50,000', 'pet friendly, warm colours',
    5.25, 6.5, 2.8, 'Confidence: high. Walls detected.', 'top_left'), row)
check('generation prompt combines fields', FakePipeline.last_prompt and all(
    part in FakePipeline.last_prompt for part in (
        'walnut bookshelf', 'living room', 'modern', '₹50,000',
        'pet friendly', '5.25 m', '6.50 m', '2.80 m')), FakePipeline.last_prompt)

res = client.get('/design/%d' % d.id)
html = res.get_data(as_text=True)
wanted_page = ('a walnut bookshelf', 'Living room', '₹50,000',
               'pet friendly, warm colours', 'W 5.25 m',
               'Confidence: high', 'Save placement')
missing = [text for text in wanted_page if text not in html]
check('result page shows room details', res.status_code == 200 and not missing,
      missing or res.status_code)

# --- whole-room mode ------------------------------------------------------
res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'whole.jpg'),
    'prompt': 'a calm modern living room', 'mode': 'whole',
}, content_type='multipart/form-data')
with web.app.app_context():
    whole = Design.query.filter_by(prompt='a calm modern living room').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(whole.id if whole else None)
    if whole:
        DESIGN_FILES.append((whole.input_image, whole.mask_image, whole.output_image))
    mask_name = whole.mask_image if whole else None
check('whole-room design saved', res.status_code == 302 and bool(whole)
      and whole.position == 'whole_room', (res.status_code,
                                           whole.position if whole else None))
check('whole-room prompt flagged', FakePipeline.last_prompt and
      'Redesign the entire visible room' in FakePipeline.last_prompt,
      FakePipeline.last_prompt)
if mask_name:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask', mask_name))
    check('whole-room mask is fully white',
          all(ext[0] == ext[1] == 255 for ext in mask.getextrema()),
          mask.getextrema())

# --- custom area design ---------------------------------------------------
res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'custom.jpg'),
    'prompt': 'a custom area bookshelf', 'position': 'custom',
    'mask_coords':'25,25,75,75', 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    custom_design = Design.query.filter_by(prompt='a custom area bookshelf').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(custom_design.id if custom_design else None)
    if custom_design:
        DESIGN_FILES.append((custom_design.input_image, custom_design.mask_image,
                             custom_design.output_image))
check('custom design saved', res.status_code == 302 and bool(custom_design)
      and custom_design.position == 'custom',
      (res.status_code, custom_design.position if custom_design else None))
stored_coords = custom_design.mask_coords if custom_design else None
check('custom coords stored on design', stored_coords == '25,25,75,75', stored_coords)
if custom_design:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask',
                                   custom_design.mask_image))
    check('custom design mask PNG has white box only at coords',
          mask_is_exact(mask, (128, 128, 383, 383)))
    html = client.get('/design/%d' % custom_design.id).get_data(as_text=True)
    check('result page labels custom area', 'Custom area edited' in html)
    check('result page shows mask overlay with before/after',
          'class="mask-overlay"' in html and 'Before' in html and 'After' in html
          and custom_design.mask_image in html and 'id="toggleMask"' in html)

# The browser drag editor posts normalized 0-1 coords in the hidden field.
res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'drag.jpg'),
    'prompt': 'a dragged area bookshelf', 'position': 'custom',
    'mask_coords': '0.25,0.25,0.75,0.75', 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    drag_design = Design.query.filter_by(prompt='a dragged area bookshelf').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(drag_design.id if drag_design else None)
    if drag_design:
        DESIGN_FILES.append((drag_design.input_image, drag_design.mask_image,
                             drag_design.output_image))
check('normalized hidden field posts correctly',
      res.status_code == 302 and bool(drag_design)
      and drag_design.position == 'custom'
      and drag_design.mask_coords == '25,25,75,75',
      (res.status_code, drag_design.mask_coords if drag_design else None))
if drag_design:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask',
                                   drag_design.mask_image))
    check('dragged mask PNG matches box', mask_is_exact(mask, (128, 128, 383, 383)))

# Even a generation that paints the whole canvas must be clipped to the mask.
res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'painted.jpg'),
    'prompt': 'paint red inside the custom box', 'position': 'custom',
    'mask_coords': '25,25,75,75', 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    painted = Design.query.filter_by(prompt='paint red inside the custom box').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(painted.id if painted else None)
    if painted:
        DESIGN_FILES.append((painted.input_image, painted.mask_image,
                             painted.output_image))
check('masked generation saved', res.status_code == 302 and bool(painted),
      (res.status_code, painted.position if painted else None))
if painted:
    uploads = os.path.join(ROOT, 'static', 'uploads')
    src = Image.open(os.path.join(uploads, 'input', painted.input_image)).convert('RGB')
    out = Image.open(os.path.join(uploads, 'output', painted.output_image)).convert('RGB')
    gray = Image.open(os.path.join(uploads, 'mask', painted.mask_image)).convert('L')
    sp, op, mp = src.load(), out.load(), gray.load()
    # JPEG encoding bleeds a few pixels across a hard red/beige edge, so sample
    # away from the box border; the compositing itself is exact before saving.
    x1, y1, x2, y2 = 128, 128, 383, 383
    margin = 8
    inside_bad, outside_bad = [], []
    for y in range(src.height):
        for x in range(src.width):
            if (abs(x - x1) <= margin or abs(x - x2) <= margin
                    or abs(y - y1) <= margin or abs(y - y2) <= margin):
                continue
            if mp[x, y] > 127:
                red, green, blue = op[x, y]
                if not (red > 200 and green < 60 and blue < 60):
                    inside_bad.append((x, y, op[x, y]))
            elif op[x, y] != sp[x, y]:
                outside_bad.append((x, y, sp[x, y], op[x, y]))
    inside_ok, outside_ok = not inside_bad, not outside_bad
    check('generated pixels stay inside the white box', inside_ok and outside_ok,
          {'inside_bad': len(inside_bad), 'outside_bad': len(outside_bad),
           'first_inside': inside_bad[:2], 'first_outside': outside_bad[:2],
           'center': op[256, 256]})

res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'fallback.jpg'),
    'prompt': 'a fallback bookshelf', 'position': 'custom',
    'mask_coords':'10,10,15,15', 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    fallback_design = Design.query.filter_by(prompt='a fallback bookshelf').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(fallback_design.id if fallback_design else None)
    if fallback_design:
        DESIGN_FILES.append((fallback_design.input_image, fallback_design.mask_image,
                             fallback_design.output_image))
check('invalid custom coords fall back to centre',
      res.status_code == 302 and bool(fallback_design)
      and fallback_design.position == 'middle_center',
      (res.status_code, fallback_design.position if fallback_design else None))
check('invalid custom coords not stored',
      bool(fallback_design) and not fallback_design.mask_coords,
      fallback_design.mask_coords if fallback_design else None)
if fallback_design:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask',
                                   fallback_design.mask_image))
    expected_box = web.masking.mask_box('middle_center', 512)
    check('fallback mask PNG is centre zone only', mask_is_exact(mask, expected_box),
          expected_box)

# --- ordinary zones still use the original nine-zone mask -------------------
res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'zone.jpg'),
    'prompt': 'a walnut shelf in the corner', 'position': 'top_left',
    'mask_coords': '25,25,75,75', 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    zone_design = Design.query.filter_by(
        prompt='a walnut shelf in the corner').order_by(Design.id.desc()).first()
    DESIGN_IDS.append(zone_design.id if zone_design else None)
    if zone_design:
        DESIGN_FILES.append((zone_design.input_image, zone_design.mask_image,
                             zone_design.output_image))
check('zone design ignores stray custom coords',
      res.status_code == 302 and bool(zone_design)
      and zone_design.position == 'top_left' and not zone_design.mask_coords,
      (res.status_code, zone_design.position if zone_design else None,
       zone_design.mask_coords if zone_design else None))
if zone_design:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask',
                                   zone_design.mask_image))
    check('zone mask PNG matches original top-left box',
          mask_is_exact(mask, web.masking.mask_box('top_left', 512)))

# --- freehand painted area design -----------------------------------------
res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'freehand.jpg'),
    'prompt': 'paint red inside the freehand area', 'position': 'painted',
    'painted_mask': PAINTED_PNG, 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    freehand = Design.query.filter_by(prompt='paint red inside the freehand area').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(freehand.id if freehand else None)
    if freehand:
        DESIGN_FILES.append((freehand.input_image, freehand.mask_image,
                             freehand.output_image))
check('painted design saved', res.status_code == 302 and bool(freehand)
      and freehand.position == 'painted' and not freehand.mask_coords,
      (res.status_code, freehand.position if freehand else None,
       freehand.mask_coords if freehand else None))
if freehand:
    uploads = os.path.join(ROOT, 'static', 'uploads')
    mask = Image.open(os.path.join(uploads, 'mask', freehand.mask_image))
    gray = mask.convert('L')
    check('painted mask PNG has white only in the painted rectangle',
          mask.format == 'PNG' and gray.getbbox() == (100, 100, 380, 380)
          and gray.getextrema() == (0, 255), gray.getbbox())
    src = Image.open(os.path.join(uploads, 'input', freehand.input_image)).convert('RGB')
    out = Image.open(os.path.join(uploads, 'output', freehand.output_image)).convert('RGB')
    sp, op, mp = src.load(), out.load(), gray.load()
    inside_bad, outside_bad = [], []
    for y in range(src.height):
        for x in range(src.width):
            if (abs(x - 100) <= 8 or abs(x - 379) <= 8
                    or abs(y - 100) <= 8 or abs(y - 379) <= 8):
                continue
            if mp[x, y] > 127:
                red, green, blue = op[x, y]
                if not (red > 200 and green < 60 and blue < 60):
                    inside_bad.append((x, y, op[x, y]))
            elif op[x, y] != sp[x, y]:
                outside_bad.append((x, y, sp[x, y], op[x, y]))
    check('painted area changes and the rest stays unchanged',
          not inside_bad and not outside_bad,
          {'inside_bad': len(inside_bad), 'outside_bad': len(outside_bad),
           'center': op[240, 240], 'corner': op[5, 5]})
    html = client.get('/design/%d' % freehand.id).get_data(as_text=True)
    check('result page labels painted area and previews mask',
          'Custom painted area edited' in html and 'mask-overlay' in html
          and freehand.mask_image in html and 'id="toggleMask"' in html
          and 'class="mask-preview"' in html)

res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'paint-fallback.jpg'),
    'prompt': 'a painted fallback shelf', 'position': 'painted',
    'painted_mask': 'not-a-png', 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    paint_fallback = Design.query.filter_by(prompt='a painted fallback shelf').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(paint_fallback.id if paint_fallback else None)
    if paint_fallback:
        DESIGN_FILES.append((paint_fallback.input_image, paint_fallback.mask_image,
                             paint_fallback.output_image))
check('invalid painted PNG falls back to centre',
      res.status_code == 302 and bool(paint_fallback)
      and paint_fallback.position == 'middle_center' and not paint_fallback.mask_coords,
      (res.status_code, paint_fallback.position if paint_fallback else None))
if paint_fallback:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask',
                                   paint_fallback.mask_image))
    check('painted fallback mask is centre zone only',
          mask_is_exact(mask, web.masking.mask_box('middle_center', 512)))

res = client.post('/design', data={
    'image': (io.BytesIO(IMAGE), 'zone-paint.jpg'),
    'prompt': 'a zone that ignores paint', 'position': 'top_left',
    'painted_mask': PAINTED_PNG, 'mode': 'zone',
}, content_type='multipart/form-data')
with web.app.app_context():
    zone_paint = Design.query.filter_by(prompt='a zone that ignores paint').order_by(
        Design.id.desc()).first()
    DESIGN_IDS.append(zone_paint.id if zone_paint else None)
    if zone_paint:
        DESIGN_FILES.append((zone_paint.input_image, zone_paint.mask_image,
                             zone_paint.output_image))
check('preset ignores stray painted PNG',
      res.status_code == 302 and bool(zone_paint)
      and zone_paint.position == 'top_left' and not zone_paint.mask_coords,
      (res.status_code, zone_paint.position if zone_paint else None))
if zone_paint:
    mask = Image.open(os.path.join(ROOT, 'static', 'uploads', 'mask',
                                   zone_paint.mask_image))
    check('preset mask with stray PNG stays top-left',
          mask_is_exact(mask, web.masking.mask_box('top_left', 512)))

# --- /design/<id>/placement ----------------------------------------------
url = '/design/%d/placement' % d.id
payload = {'items': [{
    'src': '/static/uploads/products/lamp.jpg', 'name': 'Lamp',
    'rx': 0.91, 'ry': 2.0, 'scale': 5, 'rotation': 725,
}]}
login_as(ids['other'])
check('placement rejects non-owner', client.post(url, json=payload).status_code == 403)
login_as(ids['customer'])
res = client.post(url, json=payload)
check('placement saves for owner', res.status_code == 200 and
      json.loads(res.data).get('count') == 1, (res.status_code, res.data[:120]))
with web.app.app_context():
    saved = json.loads(Design.query.get(d.id).placement_json)
check('placement values validated', saved['items'][0] == {
    'src': '/static/uploads/products/lamp.jpg', 'name': 'Lamp',
    'product_id': None, 'rx': 0.91, 'ry': 1.0, 'scale': 0.7,
    'rotation': 5.0}, saved)

# A catalogue item placed on the design must link back to the exact uploaded
# product image, and its shopkeeper-entered details must appear in "Where to buy it".
from database import Product, ShopProfile  # noqa: E402
product_file = 'backend_check_lamp_%s.jpg' % suffix
product_path = os.path.join(ROOT, 'static', 'uploads', 'products', product_file)
Image.new('RGB', (80, 80), (200, 160, 90)).save(product_path)
with web.app.app_context():
    profile = ShopProfile(owner_id=ids['other'], shop_name='Backend Test Interiors',
                          city='Koramangala', address='12 Test Street',
                          phone='9876500000', verified=True)
    db.session.add(profile)
    db.session.flush()
    shop_product = Product(owner_id=ids['other'], name='Backend Test Lamp',
                           category='Lighting', price=1234.5,
                           dimensions='40x40x120 cm',
                           description='A shopkeeper-entered test lamp',
                           availability='in_stock', image_file=product_file)
    db.session.add(shop_product)
    db.session.commit()
    shop_product_id = shop_product.id
login_as(ids['customer'])
placed = client.post(url, json={'items': [{
    'src': '/static/uploads/products/' + product_file, 'name': 'Backend Test Lamp',
    'product_id': shop_product_id, 'rx': 0.5, 'ry': 0.5, 'scale': 0.2,
    'rotation': 0,
}]})
result_html = client.get('/design/%d' % d.id).get_data(as_text=True)
check('placed product keeps its exact image and product id',
      placed.status_code == 200 and product_file in result_html and
      '"product_id": %d' % shop_product_id in result_html,
      (placed.status_code, shop_product_id))
check('where-to-buy shows shopkeeper details', all(part in result_html for part in (
    'Backend Test Lamp', '₹1234.50', '40x40x120 cm',
    'A shopkeeper-entered test lamp', 'Backend Test Interiors',
    'Koramangala', '12 Test Street', '9876500000')),
    'name, price, dimensions, description and shop contact')
with web.app.app_context():
    db.session.delete(db.session.get(Product, shop_product_id))
    db.session.delete(ShopProfile.query.filter_by(owner_id=ids['other']).first())
    db.session.commit()
try:
    os.remove(product_path)
except OSError:
    pass
login_as(ids['admin'])
check('placement allows admin',
      client.post(url, json={'items': []}).status_code == 200)
check('placement rejects malformed JSON',
      client.post(url, data='not json', content_type='application/json').status_code == 400)
html = client.get('/design/%d' % d.id).get_data(as_text=True)
check('result page includes saved placement',
      'saved-placement' in html and '"items": []' in html,
      'empty after admin cleared')

# --- cleanup (also registered with atexit in case of an early failure) -----
cleanup()

print('\nSUMMARY:', len(PASS), 'passed,', len(FAIL), 'failed')
if FAIL:
    print('FAILED:', FAIL)
    raise SystemExit(1)
