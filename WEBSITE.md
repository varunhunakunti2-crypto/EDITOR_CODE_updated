# AI Interior Designer — Complete Project Guide

**Repository:** https://github.com/varunhunakunti2-crypto/EDITOR_CODE_updated

A web platform that turns a single photo of a room into an AI-generated design preview, measures the space with computer vision, lets you arrange furniture directly on the result, and connects you to verified interior/shop owners through a product catalogue and in-app enquiries.

This document is website-ready: it contains the full product story, feature tour, technical architecture, setup instructions, route and database reference, testing details, limitations, and known issues.

---

## Contents

- [At a glance](#at-a-glance)
- [The six-step workflow](#the-six-step-workflow)
- [Roles and dashboards](#roles-and-dashboards)
- [Feature tour](#feature-tour)
- [Technology stack](#technology-stack)
- [Architecture and project structure](#architecture-and-project-structure)
- [Getting started](#getting-started)
- [Configuration reference](#configuration-reference)
- [Pages and routes](#pages-and-routes)
- [Data model](#data-model)
- [How the AI pipeline works](#how-the-ai-pipeline-works)
- [Testing and verification](#testing-and-verification)
- [Screenshots](#screenshots)
- [Limitations](#limitations)
- [Known issues and improvement backlog](#known-issues-and-improvement-backlog)

---

## At a glance

| | |
| --- | --- |
| **What it does** | Upload a room photo → measure it → generate a redesign → arrange furniture → contact a shop |
| **Users** | Customer / Painter, Shop Owner, Admin |
| **Generation** | Local Stable Diffusion inpainting, with an instant offline lightweight fallback |
| **Measurement** | OpenCV edge/line detection with a door-sized reference; editable dimensions |
| **Editing** | Nine preset zones, custom rectangle, freehand painted mask, or whole-room redesign |
| **Interaction** | Drag, resize, rotate and save furniture; download the arranged design as PNG |
| **Commerce** | Shop verification, product catalogue, enquiries/orders, admin moderation and reports |
| **Extras** | Voice prompt input, optional Gemini nearby-shop suggestions, optional depth assistant |
| **Data** | Local SQLite database and local image storage; no external hosting |
| **Stack** | Flask, Flask-Login, Flask-SQLAlchemy, OpenCV, PyTorch/Diffusers, vanilla JS |

---

## The six-step workflow

The project brief describes one AI-powered platform with three dashboards — Customer/Painter, Furniture Shop Owner and Admin — that brings computer vision, generated previews, interactive space planning and an online catalogue together. The complete working flow is:

| Step | Stage | What happens in the app |
| --- | --- | --- |
| 1 | **User login** | Sign up as Customer, Painter or Shop Owner. Admin is never self-selected; it is bootstrapped from `.env`. Each role lands on its own dashboard. |
| 2 | **Upload room image** | `/design` accepts a PNG/JPG/JPEG room photo plus a typed or spoken prompt, with optional room details and style reference. |
| 3 | **AI room detection and measurement** | **Analyze room** calls `/api/analyze-room`; OpenCV estimates width, length and height, writes an annotated overlay, and fills editable inputs. |
| 4 | **AI design generation** | Room type, style, budget, preferences, dimensions and an edit mask are combined into a prompt; local inpainting produces the preview. |
| 5 | **Interactive furniture placement** | On `/design/<id>`, drag products from verified shops onto the result, move, resize and rotate them, save the arrangement, and export a PNG. |
| 6 | **Product details and shop connection** | `/products` shows verified shops; the **Ask shop owner** form creates an enquiry/order and `/my/enquiries` tracks its status. |

---

## Roles and dashboards

Sign-up allows **customer**, **painter** and **shop_owner**. All routes are guarded by role, with admin override. Existing accounts without a role are migrated to `customer` automatically.

| Role | Landing page | Capabilities |
| --- | --- | --- |
| **Customer / Painter** | `/dashboard` | Create designs, analyze rooms, place furniture, browse the catalogue, send and track enquiries, flag products |
| **Shop Owner** | `/shop` | Maintain shop profile and products, manage availability, answer enquiries; products stay private until an admin verifies the shop |
| **Admin** | `/admin` | View users/designs, verify or revoke shops, moderate products, inspect reports and activity |

To create the first Admin, register normally, set `BOOTSTRAP_ADMIN_USERNAME` in `.env` to that existing username, and restart the app. The promotion only happens when no admin exists.

---

## Feature tour

### Design studio (`/design`)

- Upload a room photo and optionally a **style reference image**. The reference is analysed for dominant colours, brightness, saturation and edge density; short aesthetic cues are appended to the generation prompt only.
- Record room type, style, budget, preferences and measured dimensions. A room summary appears on the result page.
- Enter the prompt by typing or by microphone (browser `MediaRecorder` → 16 kHz WAV → `/transcribe` → Google Web Speech).
- Choose one of four edit modes:

| Mode | Behaviour |
| --- | --- |
| **Add one item in a zone** | Nine preset zones; centre is the default. |
| **Custom area** | Drag a rectangle on the preview; normalized `x1,y1,x2,y2` values are validated and stored as percentages. Area must be between 1% and 85% of the image. |
| **Paint area** | Freehand brush/eraser on a 512×512 hidden canvas; exports a black/white PNG mask stored in the existing mask column. Invalid or blank paint data falls back to the centre zone. |
| **Redesign the whole room** | Fully white mask — the entire image is regenerated. |

Masks are lossless PNGs: exactly white inside the selection and exactly black outside. Generated pixels are pasted back through the mask, so everything outside the white area keeps the original photo's pixels. Results are labelled **Custom area edited** or **Custom painted area edited**, and the result page offers a Before/After view with a mask overlay toggle.

### Room measurement

`room_analysis.py` uses CLAHE-enhanced grayscale images, Canny edges and Hough lines, clusters wall boundaries and uses a known reference object (a 2 m door by default) to convert pixels to metres. It returns `width_m`, `length_m`, `height_m`, a confidence note, reference details and an annotated overlay saved under `static/uploads/analysis/`. Manual overrides are accepted both in the browser and from the CLI:

```bash
python room_analysis.py room.jpg --reference-pixels 180
python room_analysis.py room.jpg --width 5.5 --length 6 --height 2.8
```

The design page calls `POST /api/analyze-room`, fills editable dimension inputs, and offers a paint quantity/cost estimate via `/api/estimate-paint`. Wall auto-segmentation is available through `/api/segment-wall`.

### Depth assistant (optional)

`depth.py` lazily loads Depth Anything V2, produces a colourized relative-depth preview (`COLORMAP_MAGMA`) and a short natural-language geometry hint. Depth cues are only added to the generation prompt when **Use depth cues** is ticked. `/depth-status` reports load state; set `DEPTH_ENABLED=0` to hide the feature entirely.

### Furniture placement (`/design/<id>`)

- The editor uses **your uploaded room photo** as its base, so the image you supplied is shown as-is rather than an AI-generated replacement. The **AI result** button switches the background to the generated preview without changing the arrangement.
- Catalogue items are the exact images uploaded by shopkeepers — they are never regenerated by AI.
- Drag catalogue items from the palette, click to drop in the centre, or drop an image from the desktop.
- Move items by dragging, resize by scrolling over them, rotate with ↺ / ↻ buttons or Shift/Alt + wheel.
- Newly placed items snap to a detected coloured frame (pink/rose HSV) or the saved custom/painted area, keeping their aspect ratio; **Fit to frame** repeats the snap.
- **Save placement** stores each item's `src`, `name`, `rx`, `ry`, `scale` and `rotation` (normalised to -180..180) in the design record; arrangements are restored exactly on reopen.
- **Download design** flattens the items onto the result image and saves a rotated PNG.

### Shop catalogue and enquiries

- The result page's **Where to buy it** panel shows the shopkeeper-entered details for products placed on the design: name, category, price, dimensions, availability, description, shop name/city/address/phone and a link to the product page where the customer can enquire.
- Shop owners create a profile (`/shop/profile`) with name, city, address and phone. Any edit resets verification to pending.
- Admin verifies or revokes shops at `/admin/shops/<owner_id>/verify`. Only verified shops appear in the public catalogue; hidden products never appear.
- Owners add, edit and delete products with images, prices, dimensions, descriptions and availability (`in_stock`, `out_of_stock`, `made_to_order`).
- Customers browse `/products`, open `/products/<id>`, optionally link a design, and send an **enquiry** or **order**.
- Shop owners manage an inbox at `/shop/enquiries` and set statuses `new`, `responded`, `closed`; customers follow their messages on `/my/enquiries`.

### Admin tools

- `/admin/users` — accounts with roles, design/product counts and shop links.
- `/admin/shops`, `/admin/shops/<owner_id>` — verification queue and individual shop catalogues.
- `/admin/products` — moderation queue (flagged first) with hide, restore and remove actions.
- `/admin/reports` — live counts by role, verification, product availability/moderation, room type/style, enquiry kind/status, plus recent activity.

---

## Technology stack

| Layer | Technologies |
| --- | --- |
| Backend | Flask, Flask-Login, Flask-SQLAlchemy, Werkzeug password hashing |
| Database | SQLite (`instance/interior_design.db`) with a hand-written startup schema upgrade |
| Computer vision | OpenCV (`opencv-python-headless`), Pillow, NumPy |
| Generative AI | PyTorch, Diffusers (`StableDiffusionInpaintPipeline` + DPM Solver), Transformers (`Depth Anything V2`) |
| External services | Google Gemini (nearby shops), Google Web Speech (voice), Google Maps links, Nominatim (browser geolocation reverse lookup) |
| Frontend | Jinja2 templates, vanilla JavaScript, CSS; Playwright/Chromium for browser tests |
| Deployment note | Runs via Flask development server on `0.0.0.0:5000` |

---

## Architecture and project structure

The application is a monolithic Flask app (`app.py`) with thin SQLAlchemy models (`database.py`) and pure helper modules. Heavy models are lazy-loaded behind locks, and the inpainting engine is preloaded in a startup daemon thread so page rendering never blocks. Schema changes are handled by `upgrade_schema()` rather than a migration framework.

```text
EDITOR_CODE_updated/
├── app.py                     # Flask app: all routes, guards, lazy AI loading
├── config.py                  # .env parsing and settings
├── database.py                # SQLAlchemy models + upgrade_schema()
├── room_analysis.py           # OpenCV room measurement, overlays, paint estimates
├── depth.py                   # Depth Anything V2 preview and geometry hints
├── prompt_builder.py          # Prompt and room-summary construction
├── masking.py                 # Zone/custom/painted mask creation and validation
├── reference_style.py         # Reference photo colour/style analysis
├── places.py                  # Gemini nearby-shop suggestions and Maps links
├── voice.py                   # Speech-to-text wrapper
├── code1_*.py                 # Standalone Replicate / diffusion experiments (not used by app)
├── templates/                 # 23 Jinja templates (design.html and result.html are the core UI)
├── static/css/style.css       # Styles
├── static/JS/                 # app.js, placement.js, freehand_mask.js, region_mask.js, mask.js (legacy)
├── tests/                     # 11 test scripts (HTTP, in-process, OpenCV, Playwright)
├── docs/screenshots/          # Generated UI captures
├── instance/                  # SQLite database (gitignored)
├── uploads/ + static/uploads/ # Runtime images (gitignored)
├── .env.example               # Safe configuration template
├── requirements.txt           # Python dependencies
└── README.md                  # Developer README
```

Uploaded design images are written to `uploads/` and copied to `static/uploads/` for serving. Product images go directly to `static/uploads/products/`. Anonymous uploads, databases, caches and `.env` are gitignored.

---

## Getting started

```bash
git clone https://github.com/varunhunakunti2-crypto/EDITOR_CODE_updated.git
cd EDITOR_CODE_updated
python -m venv .venv && .venv\Scripts\activate     # Windows: source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
copy .env.example .env                              # cp on macOS/Linux
python app.py
```

Open **http://localhost:5000**. Use `localhost` rather than `127.0.0.1` if you want the microphone button to work. Python 3.10+ is recommended.

Recommended first-run sequence:

1. Set a long random `SECRET_KEY` in `.env`.
2. Register your own account as Customer, Painter or Shop Owner.
3. To create an Admin, set `BOOTSTRAP_ADMIN_USERNAME` to that username and restart the server.
4. A shop owner saves a shop profile; the admin verifies it at `/admin/shops`.
5. Visit `/model-status` and `/depth-status` to see which engines are active.

For browser tests: `pip install playwright && python -m playwright install chromium`.

---

## Configuration reference

`.env` is loaded by `config.py`; real environment variables take precedence. Only `.env.example` is committed.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | `change-me-in-.env` | Flask session signing key — set this in production |
| `BOOTSTRAP_ADMIN_USERNAME` | empty | Existing username promoted to Admin on restart if no admin exists |
| `GEMINI_API_KEY` | empty | Enables nearby-shop suggestions; empty falls back to a Maps search link |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary Gemini model; falls back to `gemini-3.5-flash`, then `gemini-flash-latest` |
| `GEMINI_TIMEOUT` | `90` | Per-request timeout in seconds |
| `SD_MODEL_ID` | `runwayml/stable-diffusion-inpainting` | Hugging Face inpainting checkpoint |
| `SD_DEVICE` | `auto` | `auto`, `cuda` or `cpu` |
| `SD_STEPS` | `30` | Diffusion inference steps |
| `SD_GUIDANCE_SCALE` | `8.0` | Prompt guidance strength |
| `SD_NEGATIVE_PROMPT` | "blurry, distorted, artifacts, …" | Negative prompt for the real SD pipeline |
| `SD_ALLOW_DOWNLOAD` | `0` | `1` allows downloading multi-GB weights on first use; otherwise the offline editor is used |
| `DEPTH_ENABLED` | `1` | Set to `0`/`false`/`no`/`off` to disable the depth UI and routes |
| `DEPTH_MODEL_ID` | `depth-anything/Depth-Anything-V2-Base-hf` | Depth checkpoint |
| `DEPTH_DEVICE` | `auto` | `auto`, `cuda` or `cpu` |
| `DEPTH_MAX_SIZE` | `768` | Maximum image side for depth inference |
| `REPLICATE_API_TOKEN` | — | Only used by the standalone `code1_api.py` example |

With CPU-only PyTorch, the depth image processor may need:

```bash
pip install "torchvision==0.27.1+cpu" --index-url https://download.pytorch.org/whl/cpu
```

---

## Pages and routes

All routes are defined in `app.py`. `role(...)` guards use `role_required()` with admin override.

### Public / authentication

| Route | Methods | Description |
| --- | --- | --- |
| `/` | GET | Marketing landing page |
| `/register` | GET, POST | Signup with a whitelisted role (customer/painter/shop_owner) |
| `/login`, `/logout` | GET / GET, POST | Session login and logout |
| `/model-status` | GET | Inpainting engine state: loaded, loading, error, model, device |
| `/depth-status` | GET | Depth model state |

### Design workspace

| Route | Methods | Description |
| --- | --- | --- |
| `/dashboard` | GET | Current user's designs, newest first |
| `/design` | GET, POST | Design form and full generation workflow |
| `/design/<id>` | GET | Before/After result, shop suggestions, placement editor |
| `/design/<id>/placement` | POST | Save validated placement JSON (owner/admin only) |
| `/api/analyze-room` | POST | Room dimension estimation from a photo |
| `/api/segment-wall` | POST | Wall auto-segmentation PNG data URL |
| `/api/estimate-paint` | POST | Paint quantity/cost estimate |
| `/api/estimate-depth` | POST | Depth preview, hint and statistics |
| `/transcribe` | POST | WAV audio → recognized prompt text |
| `/profile` | GET | Account page |

### Shop and catalogue

| Route | Methods | Description |
| --- | --- | --- |
| `/shop` | GET | Shop owner dashboard |
| `/shop/profile` | GET, POST | Create/update shop identity; resets verification |
| `/shop/products` | GET | Owner's products with identity panel |
| `/shop/products/add` | GET, POST | Product creation with image upload |
| `/shop/products/<id>/edit` | GET, POST | Edit product fields and optional image |
| `/shop/products/<id>/delete` | POST | Delete product, image and linked enquiries |
| `/shop/products/<id>/availability` | POST | Set in stock / out of stock / made to order |
| `/products` | GET | Public catalogue of verified, visible products |
| `/products/<id>` | GET | Product detail with seller information |
| `/products/<id>/enquire` | POST | Send an enquiry or order |
| `/products/<id>/flag` | POST | Flag a listing for admin review |
| `/my/enquiries` | GET | Customer's sent enquiries and statuses |
| `/shop/enquiries` | GET | Owner/admin enquiry inbox |
| `/shop/enquiries/<id>/status` | POST | Set new/responded/closed |

### Administration

| Route | Methods | Description |
| --- | --- | --- |
| `/admin` | GET | Counts, users, recent designs/enquiries, pending shops |
| `/admin/users` | GET | All accounts |
| `/admin/shops` | GET | All shop owners with verification/product totals |
| `/admin/shops/<owner_id>` | GET | One shop's catalogue and profile |
| `/admin/shops/<owner_id>/verify` | POST | Verify or revoke a shop |
| `/admin/products` | GET | Moderation queue |
| `/admin/products/<id>/moderate` | POST | Hide, unhide or remove a product |
| `/admin/reports` | GET | Live platform statistics |

---

## Data model

SQLite database: `instance/interior_design.db`, created automatically.

| Table | Key fields | Notes |
| --- | --- | --- |
| **user** | `id`, `username`, `email`, `password` (Werkzeug hash), `role`, `created_at` | Roles: customer, painter, shop_owner, designer, admin |
| **design** | `id`, `user_id`, `input_image`, `mask_image`, `output_image`, `prompt`, `position`, `mask_coords`, `location`, `places_json`, `room_type`, `style`, `budget`, `preferences`, `width_m`, `length_m`, `height_m`, `detection_notes`, `placement_json`, `created_at` | `mask_coords` stores percentages like `25,25,75,75` |
| **product** | `id`, `owner_id`, `name`, `category`, `price`, `description`, `dimensions`, `availability`, `image_file`, `flagged`, `hidden`, `created_at` | Visibility depends on shop verification and `hidden` |
| **shop_profile** | `id`, `owner_id` (unique), `shop_name`, `city`, `address`, `phone`, `verified`, `submitted_at` | One profile per owner |
| **enquiry** | `id`, `product_id`, `customer_id`, `shop_owner_id`, `design_id`, `message`, `status`, `kind`, `created_at` | Kinds: enquiry/order; statuses: new/responded/closed |

`upgrade_schema()` runs at startup: it adds missing columns to older databases, creates newer tables, backfills roles and timestamps, promotes the configured bootstrap admin when no admin exists, and migrates legacy shop owners as verified.

---

## How the AI pipeline works

### Generation (`POST /design`)

1. Validate the photo and prompt; determine edit mode and position.
2. Save the room photo (and optional reference photo) under UUID names.
3. Resize to 512×512; build a full-white, painted, custom-rectangle or preset-zone mask.
4. Optionally add a depth geometry cue.
5. Get the pipeline via a lazy loader: cached weights first, optional download second, otherwise the deterministic `LightweightEditor`.
6. Build the prompt from the user's text plus room type, style, budget, preferences, dimensions and reference-style cues.
7. Run inference with `torch.inference_mode()`, configured steps/guidance/negative prompt.
8. Paste generated pixels back through the mask — pixels outside never change.
9. Call Gemini for nearby shops, insert the `Design` row, and redirect to the result.

The fallback editor applies saturation/contrast/colour-wash changes inside the mask; it is deliberately non-generative and `/model-status` reports when it is active.

### Supporting modules

| Module | Responsibility |
| --- | --- |
| `masking.py` | Nine presets + custom/painted/whole-room masks, coordinate bounds (1–85% area), PNG data-URL decoding and thresholding |
| `prompt_builder.py` | Prompt composition, room summary, room types and styles |
| `reference_style.py` | HSV dominant colours, brightness, saturation and edge density → short style cues |
| `depth.py` | Thread-safe depth model loading, inference, natural-language hint, colourized preview |
| `room_analysis.py` | Edge/line detection, wall-pair selection, door reference, overlays and paint estimates |
| `places.py` | Gemini JSON parsing with model fallbacks and a never-raise contract; Maps links |
| `voice.py` | Google Web Speech wrapper with user-safe errors |

The four `code1_*.py` files and the Colab notebook are standalone experiments (Replicate InstructPix2Pix, SD 2 inpainting); they are not part of the Flask application.

---

## Testing and verification

`tests/test_all.py` is the master runner for nine suites. Start the server first for HTTP/browser suites:

```bash
python app.py
python tests/test_all.py
```

Individual suites:

```bash
python tests/smoke_test.py            # HTTP/DB end-to-end checks (stdlib only)
python tests/backend_check.py         # In-process Flask checks with stubbed AI
python tests/room_analysis_check.py   # OpenCV measurement on synthetic and real rooms
python tests/depth_check.py           # Depth routes, hints and prompt opt-in (stubbed)
python tests/admin_check.py           # Verification, moderation and report counts
python tests/flow_check.py            # Real-browser six-step journey
python tests/shop_flow_check.py       # Real-browser shop journey
python tests/placement_check.py       # Real-browser furniture editor checks
python tests/browser_check.py         # Full Playwright suite and screenshot generator
```

Recorded results for this build: smoke **174/174**, browser **77/77** with zero console errors, backend **69/69**, room analysis **21/21**, flow **12/12**, shop flow **20/20**, admin **28/28**, placement **14/14**. Tests create temporary demo data and clean it up. `tests/test_browser_live_submit.py` is an ad-hoc helper outside the master runner.

---

## Screenshots

Generated by `tests/browser_check.py` into `docs/screenshots/`.

| Screen | Preview |
| --- | --- |
| Home | ![Home](docs/screenshots/01-home.png) |
| Register | ![Register](docs/screenshots/02-register.png) |
| Shop dashboard | ![Shop dashboard](docs/screenshots/03-shop-dashboard.png) |
| Product list | ![Product list](docs/screenshots/04-product-list.png) |
| Add product | ![Add product](docs/screenshots/05-add-product.png) |
| Catalogue | ![Catalogue](docs/screenshots/06-catalogue.png) |
| Product detail | ![Product detail](docs/screenshots/07-product-detail.png) |
| Result + placement | ![Placement](docs/screenshots/08-result-placement.png) |
| Customer dashboard | ![Dashboard](docs/screenshots/09-customer-dashboard.png) |
| Admin dashboard | ![Admin](docs/screenshots/10-admin-dashboard.png) |
| Admin users | ![Users](docs/screenshots/11-admin-users.png) |
| Admin shops | ![Shops](docs/screenshots/12-admin-shops.png) |
| Admin reports | ![Reports](docs/screenshots/14-admin-reports.png) |
| Custom area | ![Custom area](docs/screenshots/14-custom-area.png) |
| Painted area | ![Painted area](docs/screenshots/14-painted-area.png) |
| Product moderation | ![Moderation](docs/screenshots/15-product-moderation.png) |
| My enquiries | ![Enquiries](docs/screenshots/16-my-enquiries.png) |
| Rotated placement | ![Rotated](docs/screenshots/17-result-rotated.png) |

Six-step walkthrough:

| Step | Preview |
| --- | --- |
| 1 · Login | ![Login](docs/screenshots/18-step1-login.png) |
| 2 · Room upload | ![Upload](docs/screenshots/19-step2-upload.png) |
| 3 · CV measurement | ![Measurement](docs/screenshots/20-step3-measurement.png) |
| 4 · Design generation | ![Result](docs/screenshots/21-step4-result.png) |
| 5 · Furniture placement | ![Furniture](docs/screenshots/22-step5-placement.png) |
| 6 · Product and shop | ![Shop](docs/screenshots/23-step6-product.png) |
| Admin / Designer / Shop owner | ![Admin](docs/screenshots/24-admin-walkthrough.png) ![Designer](docs/screenshots/25-designer-walkthrough.png) ![Shop owner](docs/screenshots/26-shop-owner-walkthrough.png) |

---

## Limitations

- **Dimensions are approximate.** A single photo cannot provide true scale; width uses a reference object (2 m door by default) and depth/length is proportion-based. Enter known measurements before ordering furniture.
- **Diffusion weights are optional.** Cached weights are used automatically; without them the offline editor runs instantly unless `SD_ALLOW_DOWNLOAD=1`. CPU diffusion is much slower than GPU.
- **Gemini is optional.** Without an API key or internet, generation and catalogue still work; only nearby-shop suggestions are unavailable, and suggested details must be confirmed with the shop.
- **Enquiries are in-app only.** There is no email/SMS notification, live chat, payment, checkout or delivery tracking; shop owners update statuses manually.
- **Voice input needs internet** and microphone permission; typing works offline.
- **Data stays local.** SQLite and uploaded images live under `instance/` and `static/uploads/`; there is no external hosting or multi-user deployment layer.
- **Development server.** The app currently runs with `debug=True` on `0.0.0.0:5000` — not a production-grade deployment.

---

## Known issues and improvement backlog

These are discrepancies and gaps found during a full source review; none are fixed here.

1. **Auto wall segmentation is broken end-to-end.** `templates/design.html` calls `paint.updateOutput()`, which does not exist in `static/JS/freehand_mask.js`. The detected wall is drawn on the visible canvas but never reaches the hidden `painted_mask` field, so generation falls back to the centre zone. No test covers this path.
2. **`detection_notes` never reach the prompt.** `build_prompt()` accepts them, but `POST /design` omits them from the call. Notes are displayed but only numeric dimensions affect generation.
3. **Documentation/config mismatch on depth.** `README.md` and `depth.py` still describe Depth Anything V2 Small/512 while `config.py` uses Base/768.
4. **Standalone script bug.** `code1_work_pretrained.py` calls an undefined `LocalImageEditor`; `code1_api.py` needs `replicate` and `requests`, which are absent from `requirements.txt`.
5. **Unused edge map.** `room_analysis.py` computes `edges_closed` but never uses it.
6. **Security hardening.** No CSRF protection; no password policy; uploads validated by extension only; `safe_next()` permits any local path starting with `/`; `register()` accesses form fields directly.
7. **Unbounded paint estimate input.** `/api/estimate-paint` accepts raw floats without the bounds checks used elsewhere.
8. **Import-time side effects.** Importing `app.py` creates directories, migrates the DB and starts model preloading; tests stub the pipeline only after import, so a real model load can race with tests.
9. **Legacy APIs.** `Model.query.get()` and similar patterns are deprecated in SQLAlchemy 2.x; schema changes are hand-written rather than migration-managed.
10. **Colour-specific frame detection.** `detect_frame_box()` only detects pink/rose frames; other colours fall back to saved mask coordinates.
11. **Test coverage gap.** `test_browser_live_submit.py` is outside `test_all.py`, creates a permanent QA user, and writes a screenshot not present in the repository.
