#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""alawfaar.com static builder.

Generates, from data/*.json:
  - one shareable page per flyer magazine:  /<store-dir>/<flyer-number>/
  - "price today" pages:                    /price/ and /price/<slug>/
  - the search page:                        /search/   (noindex)
  - post-processing of the generated store/category pages (offer -> flyer links,
    category links, long-page collapse, alternatives block for chains whose
    flyer has expired)
  - sitemap.xml

Idempotent: safe to run after every data deploy. Run from anywhere:
    python3 tools/build_site.py
"""
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://alawfaar.com"
MARK = "<!--ALW-ENH-->"
FEATURES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "features.json")
DEFAULT_FEATURES = {"noicon": True, "cards": True, "collapse": True, "alts": True,
                    "flyers": True, "prices": True, "search": True}


def features():
    f = dict(DEFAULT_FEATURES)
    if os.path.exists(FEATURES_PATH):
        try:
            with open(FEATURES_PATH, encoding="utf-8") as fh:
                f.update(json.load(fh))
        except Exception as e:
            print("features.json ignored: %s" % e)
    return f

AR_MONTHS = ["", "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
             "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

CSP = ('<meta name="referrer" content="strict-origin-when-cross-origin">'
       '<meta http-equiv="Content-Security-Policy" content="default-src \'self\'; '
       'script-src \'self\' \'unsafe-inline\' https://www.googletagmanager.com '
       'https://www.google-analytics.com https://connect.facebook.net; '
       'style-src \'self\' \'unsafe-inline\'; img-src \'self\' data: https:; '
       'font-src \'self\' data:; connect-src \'self\' https://www.google-analytics.com '
       'https://*.google-analytics.com https://*.analytics.google.com '
       'https://www.googletagmanager.com https://www.facebook.com '
       'https://*.facebook.com https://*.facebook.net; object-src \'none\'; '
       'base-uri \'self\'; form-action \'self\'">')

PIXEL = ('<!--META-PIXEL--><script>!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){'
         'n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};if(!f._fbq)f._fbq=n;'
         'n.push=n;n.loaded=!0;n.version=\'2.0\';n.queue=[];t=b.createElement(e);t.async=!0;'
         't.src=v;s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)}(window,'
         'document,\'script\',\'https://connect.facebook.net/en_US/fbevents.js\');'
         'fbq(\'init\',\'2684714032045869\');fbq(\'track\',\'PageView\');</script>'
         '<noscript><img height="1" width="1" style="display:none" '
         'src="https://www.facebook.com/tr?id=2684714032045869&ev=PageView&noscript=1"></noscript>'
         '<!--/META-PIXEL-->')

GA = ('<script async src="https://www.googletagmanager.com/gtag/js?id=G-KNXTWFGJFE"></script>'
      '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}'
      'gtag("js",new Date());gtag("config","G-KNXTWFGJFE");</script>')

FAVICONS = ('<link rel="icon" href="/favicon.ico" sizes="48x48">'
            '<link rel="icon" type="image/png" sizes="48x48" href="/assets/favicon-48.png">'
            '<link rel="icon" type="image/png" sizes="192x192" href="/assets/favicon-192.png">'
            '<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">')

CATDIR = {"grocery": "grocery", "oils": "oils", "dairy": "dairy", "drinks": "drinks",
          "cleaning": "cleaning", "sauces": "canned-sauces", "frozen": "frozen", "household": "household"}

STAPLES = [
    ("rice", "الأرز", ["ارز"], [], "grocery"),
    ("oil", "الزيت", ["زيت", "زيوت"], ["زيتون"], "oils"),
    ("sugar", "السكر", ["سكر"], ["بدون سكر", "سكري"], "grocery"),
    ("milk", "اللبن", ["لبن", "حليب", "البان"], ["بودره"], "dairy"),
    ("chicken", "الفراخ", ["فراخ", "دجاج", "دجاجه"],
     ["اندومي", "نودلز", "شوربه", "مرقه"], "frozen"),
    ("pasta", "المكرونة", ["مكرونه", "اسباجتي", "شعريه"], [], "grocery"),
    ("tea", "الشاي", ["شاي"], [], "drinks"),
    ("soap", "الصابون", ["صابون", "صابونه"], [], "cleaning"),
    ("tissue", "المناديل", ["مناديل"], [], "cleaning"),
    ("tuna", "التونة", ["تونه"], [], "sauces"),
    ("flour", "الدقيق", ["دقيق"], ["ذره"], "grocery"),
    ("ghee", "السمنة", ["سمن", "سمنه"], [], "oils"),
    ("lentils", "العدس", ["عدس"], [], "grocery"),
    ("beans", "الفاصوليا", ["فاصوليا"], ["خضرا", "خضراء"], "grocery"),
    ("tomato-paste", "الصلصة", ["صلصه", "معجون طماطم"], [], "sauces"),
    ("detergent", "مسحوق الغسيل", ["مسحوق"], ["كيك", "كاكاو"], "cleaning"),
    ("water", "المياه", ["مياه"], ["غازيه"], "drinks"),
    ("cheese", "الجبنة", ["جبن", "جبنه"], [], "dairy"),
    ("yogurt", "الزبادي", ["زبادي", "زبادى"], [], "dairy"),
    ("juice", "العصير", ["عصير"], [], "drinks"),
]


# ---------------------------------------------------------------- small helpers
def url_of(path):
    """Make a site-relative asset path absolute so it works from any depth."""
    if not path:
        return path
    if str(path).startswith(("http://", "https://", "//")):
        return path
    return path if str(path).startswith("/") else "/" + str(path)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def norm_ar(s):
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[\u0640\u064b-\u0652]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و").replace("ة", "ه")
    return s.lower()


def cairo_today():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Africa/Cairo")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=2))).date()


def fmt_date(iso):
    try:
        y, m, d = (int(x) for x in iso.split("-"))
        return "%d %s %d" % (d, AR_MONTHS[m], y)
    except Exception:
        return iso


def norm_img_map(m):
    """Accept {id: "path"} or {id: {...}} and return {id: "path"}."""
    out = {}
    if not isinstance(m, dict):
        return out
    for k, v in m.items():
        if isinstance(v, str) and v:
            out[str(k)] = v
        elif isinstance(v, dict):
            for key in ("src", "url", "path", "img", "image", "file"):
                if isinstance(v.get(key), str) and v[key]:
                    out[str(k)] = v[key]
                    break
    return out


def load(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


def write_if_changed(path, content):
    full = os.path.join(ROOT, path)
    d = os.path.dirname(full)
    if d:
        os.makedirs(d, exist_ok=True)
    if os.path.exists(full):
        with open(full, encoding="utf-8") as f:
            if f.read() == content:
                return False
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)
    return True


# ---------------------------------------------------------------- site context
class Site(object):
    def __init__(self):
        self.flyers_doc = load("flyers.json")
        self.offers_doc = load("offers.json")
        # offers marked hidden in the data stay in offers.json but are never rendered:
        # duplicates the extractor produced twice, and rows a printed page does not have
        self.hidden_offers = [o for o in self.offers_doc["offers"] if o.get("hidden")]
        if self.hidden_offers:
            self.offers_doc["offers"] = [o for o in self.offers_doc["offers"] if not o.get("hidden")]
            print("hidden offers skipped: %d" % len(self.hidden_offers))
        self.images = load("images.json") if os.path.exists(os.path.join(ROOT, "data", "images.json")) else {}
        self.crops = {}
        if os.path.exists(os.path.join(ROOT, "data", "crops.json")):
            try:
                _cj = load("crops.json")
                if isinstance(_cj, dict) and isinstance(_cj.get("crops"), dict):
                    _cj = _cj["crops"]
                self.crops = norm_img_map(_cj)
            except Exception as e:
                print("crops.json ignored: %s" % e)
        self.dims = load("imgdims.json") if os.path.exists(os.path.join(ROOT, "data", "imgdims.json")) else {}
        self.stores = self.flyers_doc["stores"]
        self.categories = self.flyers_doc["categories"]
        self.flyers = self.flyers_doc["flyers"]
        self.channel = self.flyers_doc.get("channel_url", "")
        self.fb = self.flyers_doc.get("fb_url", "")
        self.today = cairo_today().isoformat()
        self.store_by_id = {s["id"]: s for s in self.stores}
        self.cat_by_id = {c["id"]: c for c in self.categories}
        self.store_dir = {}
        self.dir_store = {}
        for s in self.stores:
            d = s["id"]
            if not os.path.isdir(os.path.join(ROOT, d)):
                alt = None
                for name in os.listdir(ROOT):
                    if os.path.isdir(os.path.join(ROOT, name)) and name.replace("-", "") == s["id"]:
                        alt = name
                d = alt or d
            self.store_dir[s["id"]] = d
            self.dir_store[d] = s["id"]
        self.flyers_by_store = {}
        for f in self.flyers:
            self.flyers_by_store.setdefault(f["store"], []).append(f)
        self.offers_by_flyer = {}
        for o in self.offers_doc["offers"]:
            self.offers_by_flyer.setdefault(o.get("flyer_id"), []).append(o)
        self.by_key = {}
        for o in self.offers_doc["offers"]:
            k = (o["store"], o["name_ar"], round(float(o["price"]), 2))
            self.by_key.setdefault(k, o)
        self.orphans = {}
        self.title_keys = {}
        for f in self.flyers:
            k = (f["store"], f.get("valid_from"), f.get("valid_to"),
                 len(self.offers_by_flyer.get(f["id"], [])))
            self.title_keys[k] = self.title_keys.get(k, 0) + 1

    def live(self, x):
        return str(x.get("valid_to", "")) >= self.today

    def live_flyers(self, store=None):
        out = [f for f in self.flyers if self.live(f)]
        if store:
            out = [f for f in out if f["store"] == store]
        return sorted(out, key=lambda f: f["valid_from"], reverse=True)

    def store_name(self, sid):
        s = self.store_by_id.get(sid)
        return s["name_ar"] if s else sid

    def flyer_num(self, f):
        return f["id"].rsplit("-", 1)[-1]

    def flyer_path(self, f):
        return "/%s/%s/" % (self.store_dir.get(f["store"], f["store"]), self.flyer_num(f))

    def flyer_url(self, f):
        return BASE + self.flyer_path(f)

    def flyer_by_id(self, fid):
        for f in self.flyers:
            if f["id"] == fid:
                return f
        return self.orphans.get(fid)

    def offer_link(self, o):
        f = self.flyer_by_id(o.get("flyer_id"))
        if not f:
            return "/%s/" % self.store_dir.get(o["store"], o["store"])
        return "%s#p%d" % (self.flyer_path(f), max(1, int(o.get("page") or 1)))

    def flyer_page_img(self, o, idx=None):
        f = self.flyer_by_id(o.get("flyer_id"))
        if not f or not f.get("pages"):
            return None
        i = (int(o.get("page") or 1) - 1) if idx is None else idx
        i = max(0, min(len(f["pages"]) - 1, i))
        return f["pages"][i]

    def offer_img(self, o):
        return (self.crops.get(str(o["id"])) or self.images.get(str(o["id"]))
                or self.flyer_page_img(o))

    def flyer_thin(self, f, n_offers=None):
        """A flyer page with almost nothing on it: few offers and few page images.

        Thin pages stay live and linked, but they are kept out of the sitemap and
        marked noindex, because Google crawls them and declines to index them.
        """
        offers = len(self.offers_by_flyer.get(f["id"], [])) if n_offers is None else n_offers
        pages = [p for p in (f.get("pages") or []) if self.asset_exists(p)]
        return offers < 6 and len(pages) < 6

    def asset_exists(self, url):
        """True when a site-relative asset really exists on disk (external URLs count)."""
        if not url:
            return False
        p = str(url)
        if p.startswith(("http://", "https://", "//")):
            return True
        if p.startswith(BASE):
            p = p[len(BASE):]
        return os.path.exists(os.path.join(ROOT, p.lstrip("/")))

    def cat_path(self, cid):
        return "/%s/" % CATDIR.get(cid, cid)

    def cat_name(self, cid):
        c = self.cat_by_id.get(cid)
        return c["name_ar"] if c else ""


# ---------------------------------------------------------------- page chrome
def head(title, desc, path, og_image=None, noindex=False, ld=None, kind="website"):
    url = BASE + path
    img = og_image or (BASE + "/assets/og-card.png")
    if img.startswith("/"):
        img = BASE + img
    h = ['<!doctype html><html lang="ar" dir="rtl"><head>', FAVICONS, CSP, PIXEL,
         '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
         "<title>", esc(title), "</title>",
         '<meta name="description" content="', esc(desc), '">']
    if noindex:
        h.append('<meta name="robots" content="noindex,follow">')
    h += ['<link rel="canonical" href="', url, '">',
          '<link rel="alternate" hreflang="ar" href="', url, '">',
          '<link rel="alternate" hreflang="x-default" href="', url, '">',
          '<meta property="og:type" content="', kind, '">',
          '<meta property="og:locale" content="ar_EG"><meta property="og:site_name" content="الأوفر">',
          '<meta property="og:title" content="', esc(title), '">',
          '<meta property="og:description" content="', esc(desc), '">',
          '<meta property="og:url" content="', url, '">',
          '<meta property="og:image" content="', img, '">',
          '<meta name="twitter:card" content="summary_large_image">',
          '<meta name="twitter:title" content="', esc(title), '">',
          '<meta name="twitter:description" content="', esc(desc), '">',
          '<meta name="twitter:image" content="', img, '">',
          '<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/seo.css">'
          '<link rel="stylesheet" href="/site.css">']
    if ld:
        h += ['<script type="application/ld+json">', json.dumps(ld, ensure_ascii=False), '</script>']
    h += [GA, '</head>']
    return "".join(h)


def header_html(site):
    feat = getattr(site, "feat", {})
    tools = '<div class="tools">'
    if feat.get("search"):
        tools += ('<form class="sform" action="/search/" method="get" role="search">'
                  '<input type="search" name="q" placeholder="ابحث عن سلعة: أرز، لبن، بامبرز" '
                  'aria-label="بحث في العروض"><button type="submit">بحث</button></form>')
    if feat.get("prices"):
        tools += '<a class="todaybtn" href="/price/">أسعار النهارده</a>'
    tools += '</div>'
    return ('<header><div class="brand"><a href="/"><img class="logo" src="/assets/logo-light.png" '
            'width="91" height="96" alt="الأوفر"></a></div>'
            '<p>كل عروض السوبر ماركت في مكان واحد</p>' + tools + '</header>')


def footer_html():
    return ('<footer>الأسعار حسب مجلات العروض ومتاحة لفترة محدودة. راجع المتجر قبل الشراء.<br>'
            '<span class="legal"><a href="/privacy.html">سياسة الخصوصية</a> · '
            '<a href="/terms.html">شروط الاستخدام</a></span></footer>'
            '<!--COOKIE-NOTICE--><div id="alw-consent" style="position:fixed;bottom:0;left:0;right:0;'
            'z-index:9999;background:#123524;color:#fff;padding:10px 14px;font-size:14px;display:none;'
            'align-items:center;gap:10px;flex-wrap:wrap;justify-content:center;text-align:center">'
            '<span>نستخدم كوكيز وأدوات قياس (Google Analytics وMeta Pixel) لفهم الزيارات وتحسين الموقع. '
            '<a href="/privacy.html" style="color:#8fd3a8;text-decoration:underline">سياسة الخصوصية</a></span>'
            '<button onclick="localStorage.setItem(\'alw-consent\',\'1\');'
            'document.getElementById(\'alw-consent\').style.display=\'none\'" '
            'style="background:#2e7d4f;color:#fff;border:0;border-radius:8px;padding:6px 16px;'
            'font-size:14px;cursor:pointer">تمام</button></div>'
            '<script>if(!localStorage.getItem(\'alw-consent\')){var d=document.getElementById(\'alw-consent\');'
            'if(d)d.style.display=\'flex\'}</script><!--/COOKIE-NOTICE-->')


def seonav_html(site, skip_store=None):
    out = ['<nav class="seonav" aria-label="تصفح"><h2>عروض حسب السوبر ماركت</h2>']
    for s in site.stores:
        if s["id"] == skip_store:
            continue
        out.append('<a class="chip" href="/%s/">%s</a>' % (site.store_dir[s["id"]], esc(s["name_ar"])))
    out.append('<h2>عروض حسب القسم</h2>')
    for c in site.categories:
        out.append('<a class="chip" href="%s">%s</a>' % (site.cat_path(c["id"]), esc(c["name_ar"])))
    if getattr(site, "feat", {}).get("prices"):
        out.append('<h2>أسعار النهارده</h2>')
        for slug, name, _k, _x, _c in STAPLES:
            out.append('<a class="chip" href="/price/%s/">سعر %s</a>' % (slug, esc(name)))
    out.append('</nav>')
    return "".join(out)


def price_chips(limit=20):
    out = ['<div class="todaylinks"><b>أسعار النهارده:</b> ']
    out.append('<a href="/price/">كل السلع</a>')
    for slug, name, _k, _x, _c in STAPLES[:limit]:
        out.append('<a href="/price/%s/">%s</a>' % (slug, esc(name)))
    out.append('</div>')
    return "".join(out)


def share_row(site, url, text):
    wa = "https://wa.me/?text=" + urllib.parse.quote(text + " " + url)
    return ('<div class="share">'
            '<a class="btn wa" href="%s" rel="noopener">شارك على واتساب</a>'
            '<button class="btn copy" type="button" data-url="%s">انسخ اللينك</button>'
            '<a class="btn" href="%s" rel="noopener">تابع القناة على واتساب</a>'
            '</div><script>(function(){var b=document.querySelector(".btn.copy");if(!b)return;'
            'b.onclick=function(){var u=b.getAttribute("data-url");'
            'var done=function(){b.textContent="اتنسخ ✓";setTimeout(function(){b.textContent="انسخ اللينك"},2000)};'
            'if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(u).then(done,function(){prompt("انسخ اللينك:",u)});}'
            'else{prompt("انسخ اللينك:",u);}}})();</script>'
            % (wa, url, site.channel or "/"))


def discount_of(o):
    """The discount badge is COMPUTED from the two prices, never read from the stored
    discount_pct field: an audit that corrects price/old_price leaves that field behind,
    and a stale badge is a false saving claim on the page (owner 2026-12-24)."""
    try:
        price = float(o["price"])
        old = float(o.get("old_price") or 0)
    except (KeyError, TypeError, ValueError):
        return 0
    if old <= price:
        return 0
    return int(round((old - price) / old * 100))


def offer_card(site, o, link=None, img_link=None, show_store=True):
    crop = site.crops.get(str(o["id"])) or site.images.get(str(o["id"]))
    img = crop or site.offer_img(o)
    if img and not site.asset_exists(img):
        img, crop = None, None
    dims = site.dims.get(str(o["id"])) if crop else None
    disc = float(o.get("old_price") or 0) > float(o["price"])
    dpct = discount_of(o)
    ph = ""
    if img:
        inner = ('<img loading="lazy" decoding="async"%s src="%s" alt="%s - %s">'
                 % ((' width="%s" height="%s"' % (dims[0], dims[1])) if dims else "",
                    esc(url_of(img)), esc(o["name_ar"]), esc(site.store_name(o["store"]))))
        if img_link:
            inner = '<a href="%s">%s</a>' % (esc(img_link), inner)
        ph = '<div class="ph%s">%s</div>' % ("" if crop else " pageimg", inner)
    else:
        ph = ('<div class="ph nophoto" aria-hidden="true"><svg viewBox="0 0 24 24" width="46" height="46" '
              'fill="none" stroke="#9db8a6" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
              '<path d="M3 4h2l2.4 11h10.2L20 7H6.2"/><circle cx="9" cy="19" r="1.4"/>'
              '<circle cx="17" cy="19" r="1.4"/></svg></div>')
    name = esc(o["name_ar"])
    if link:
        name = '<a href="%s">%s</a>' % (esc(link), name)
    parts = ['<div class="card hasimg">', ph]
    if disc and dpct > 0:
        parts.append('<span class="badge">-%d%%</span>' % dpct)
    parts.append('<h3>%s</h3>' % name)
    pr = '%s ج' % ("%.2f" % float(o["price"]))
    if disc:
        pr += '<span class="old">%.2f</span>' % float(o["old_price"])
    parts.append('<div class="pr">%s</div>' % pr)
    meta = []
    if show_store:
        meta.append('<a href="/%s/">%s</a>' % (site.store_dir.get(o["store"], o["store"]),
                                               esc(site.store_name(o["store"]))))
    meta.append('حتى %s' % esc(o["valid_to"]))
    parts.append('<div class="meta">%s</div>' % " · ".join(meta))
    cn = site.cat_name(o.get("category"))
    if cn:
        parts.append('<a class="catlink" href="%s">%s</a>' % (site.cat_path(o["category"]), esc(cn)))
    parts.append('</div>')
    return "".join(parts)


# ---------------------------------------------------------------- flyer pages
def build_flyer_page(site, f):
    store = f["store"]
    sname = site.store_name(store)
    num = site.flyer_num(f)
    path = site.flyer_path(f)
    url = site.flyer_url(f)
    live = site.live(f)
    offers = sorted(site.offers_by_flyer.get(f["id"], []),
                    key=lambda o: (-discount_of(o), float(o["price"])))
    pages = [p for p in (f.get("pages") or []) if site.asset_exists(p)]
    dates = "من %s إلى %s" % (fmt_date(f["valid_from"]), fmt_date(f["valid_to"]))
    title = "مجلة عروض %s %s | %d عرض وصفحات المجلة كاملة" % (sname, dates, len(offers))
    if site.title_keys.get((store, f.get("valid_from"), f.get("valid_to"), len(offers)), 0) > 1:
        # two flyers of the same chain can share dates and offer counts: keep the
        # titles and descriptions distinct so Google does not read them as duplicates
        title = "مجلة عروض %s %s | %d عرض · مجلة %s" % (sname, dates, len(offers), num)
        desc_suffix = " مجلة %s." % num
    else:
        desc_suffix = ""
    thin = site.flyer_thin(f, len(offers))
    desc = "مجلة عروض %s %s: %d صفحة و%d عرض مستخرج منها بأسعارها، وصفحة لكل عرض.%s الأوفر." % (
        sname, dates, len(pages), len(offers), desc_suffix)
    ld = {"@context": "https://schema.org", "@type": "CollectionPage",
          "name": "مجلة عروض %s %s" % (sname, dates), "url": url, "inLanguage": "ar",
          "dateModified": site.today,
          "isPartOf": {"@type": "WebSite", "name": "الأوفر", "url": BASE + "/"},
          "mainEntity": {"@type": "ItemList", "numberOfItems": len(offers),
                         "itemListElement": [
                             {"@type": "ListItem", "position": i + 1,
                              "item": {"@type": "Product", "name": o["name_ar"],
                                       "offers": {"@type": "Offer", "price": "%.2f" % float(o["price"]),
                                                  "priceCurrency": "EGP",
                                                  "priceValidUntil": o["valid_to"],
                                                  "availability": "https://schema.org/InStock",
                                                  "seller": {"@type": "Organization", "name": sname},
                                                  "url": url + "#p%d" % max(1, int(o.get("page") or 1))}}}
                             for i, o in enumerate(offers[:60])]}}
    b = [head(title, desc, path, og_image=pages[0] if pages else None,
              noindex=not live, ld=ld, kind="article"), '<body>', header_html(site), '<main>']
    b.append('<nav class="crumbs"><a href="/">الرئيسية</a> › <a href="/%s/">عروض %s</a> › <span>مجلة %s</span></nav>'
             % (site.store_dir.get(store, store), esc(sname), esc(fmt_date(f["valid_from"]))))
    b.append('<h1>مجلة عروض %s — %s</h1>' % (esc(sname), esc(dates)))
    b.append('<p class="sub">%d صفحة · %d عرض مستخرج من المجلة · <span class="badge2 %s">%s</span></p>'
             % (len(pages), len(offers), "ok" if live else "exp",
                "سارية النهارده" if live else "انتهت صلاحيتها"))
    if not live:
        nxt = site.live_flyers(store)
        b.append('<div class="notice">المجلة دي خلصت. %s</div>' % (
            ('شوف <a href="%s">أحدث مجلة لـ%s</a>.' % (site.flyer_path(nxt[0]), esc(sname)))
            if nxt else ('شوف <a href="/%s/">كل عروض %s</a>.' % (site.store_dir.get(store, store), esc(sname)))))
    b.append(share_row(site, url, "مجلة عروض %s %s" % (sname, dates)))
    if pages:
        b.append('<h2 class="h2s">صفحات المجلة (%d)</h2><div class="pages">' % len(pages))
        for i, p in enumerate(pages):
            b.append('<figure id="p%d"><img loading="lazy" decoding="async" src="%s" alt="صفحة %d من مجلة عروض %s">'
                     '<figcaption>صفحة %d</figcaption></figure>' % (i + 1, esc(url_of(p)), i + 1, esc(sname), i + 1))
        b.append('</div>')
    if offers:
        b.append('<h2 class="h2s">العروض اللي في المجلة (%d)</h2><div class="grid">' % len(offers))
        store_path = "/%s/" % site.store_dir.get(store, store)
        for o in offers:
            anchor = ("#p%d" % max(1, int(o.get("page") or 1))) if pages else store_path
            b.append(offer_card(site, o, link=anchor, img_link=anchor, show_store=False))
        b.append('</div>')
    # never send a reader from here to an expired flyer: live flyers of the same
    # chain first, then live flyers of other chains (owner 2026-12-19)
    others = [x for x in site.flyers_by_store.get(store, [])
              if x["id"] != f["id"] and site.live(x)]
    cross_chain = not others
    if cross_chain:
        others = [x for x in site.flyers if x["id"] != f["id"] and site.live(x)]
    others.sort(key=lambda x: str(x.get("valid_from") or ""), reverse=True)
    if others:
        b.append('<h2 class="h2s">%s</h2><div class="flyernav">'
                 % ('مجلات سارية من سلاسل تانية' if cross_chain else 'مجلات تانية من %s' % esc(sname)))
        for x in others[:12]:
            label = ('%s — %s' % (esc(site.store_name(x["store"])), esc(fmt_date(x["valid_to"])))
                     if cross_chain else
                     '%s — %s' % (esc(fmt_date(x["valid_from"])), esc(fmt_date(x["valid_to"]))))
            b.append('<a class="chip" href="%s">%s</a>' % (site.flyer_path(x), label))
        b.append('</div>')
    b.append('<p><a class="btn" href="/%s/">كل عروض %s النهارده</a></p>'
             % (site.store_dir.get(store, store), esc(sname)))
    b.append(seonav_html(site, skip_store=store))
    b.append('</main>')
    b.append(footer_html())
    b.append('</body></html>')
    return write_if_changed(os.path.join(site.store_dir.get(store, store), num, "index.html"), "".join(b))


def build_flyer_pages(site):
    changed = []
    for f in site.flyers:
        if build_flyer_page(site, f):
            changed.append(site.flyer_path(f))
    return changed


def build_orphan_flyer_pages(site):
    """Keep flyer pages whose flyer was pruned from the data alive and honest.

    The URL stays live, the page is marked noindex (it is over), and page images
    that no longer exist are dropped instead of being referenced as broken files.
    """
    known = set(f["id"] for f in site.flyers)
    changed = []
    for sid, d in sorted(site.store_dir.items()):
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            full = os.path.join(base, name)
            if not name.isdigit() or not os.path.isdir(full):
                continue
            if not os.path.exists(os.path.join(full, "index.html")):
                continue
            fid = "%s-%s" % (sid, name)
            if fid in known:
                continue
            offers = site.offers_by_flyer.get(fid, [])
            pages = []
            adir = os.path.join(ROOT, "assets", "flyers", fid)
            if os.path.isdir(adir):
                imgs = [n for n in os.listdir(adir) if re.match(r"^p\d+\.webp$", n)]
                imgs.sort(key=lambda n: int(n[1:-5]))
                pages = ["/assets/flyers/%s/%s" % (fid, n) for n in imgs]
            vf = min([o.get("valid_from") or "" for o in offers] or [""])
            vt = max([o.get("valid_to") or "" for o in offers] or [""])
            if not vf or not vt or (not pages and not offers):
                continue
            f = {"id": fid, "store": sid, "valid_from": vf, "valid_to": vt, "pages": pages}
            site.orphans[fid] = f
            if build_flyer_page(site, f):
                changed.append(site.flyer_path(f))
    return changed


# ---------------------------------------------------------------- price pages
def word_re(word):
    """Arabic-friendly word match: optional definite article, no letter on either side."""
    return re.compile(r"(?<!\w)(?:ال)?" + re.escape(norm_ar(word)) + r"(?!\w)")


def staple_offers(site, slug, keys, exclude):
    pats = [word_re(k) for k in keys]
    exs = [word_re(x) for x in exclude]
    out = []
    for o in site.offers_doc["offers"]:
        if not site.live(o):
            continue
        n = norm_ar(o["name_ar"])
        if not any(p.search(n) for p in pats):
            continue
        if any(p.search(n) for p in exs):
            continue
        out.append(o)
    out.sort(key=lambda o: float(o["price"]))
    return out


def build_price_pages(site):
    changed = []
    summary = []
    for slug, name, keys, exclude, cat in STAPLES:
        keys = [norm_ar(k) for k in keys]
        exclude = [norm_ar(x) for x in exclude]
        offers = staple_offers(site, slug, keys, exclude)
        path = "/price/%s/" % slug
        url = BASE + path
        best = offers[0] if offers else None
        if best:
            title = "سعر %s النهارده في مصر: %.2f ج من %s | الأوفر" % (name, float(best["price"]),
                                                                      site.store_name(best["store"]))
            desc = "أرخص سعر لـ%s النهارده %.2f ج في %s (من %d عرض ساري). أسعار مجلات العروض محدثة تلقائيا." % (
                name, float(best["price"]), site.store_name(best["store"]), len(offers))
        else:
            title = "سعر %s النهارده في مصر | الأوفر" % name
            desc = "أسعار %s في عروض السوبر ماركت في مصر النهارده." % name
        ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "أسعار %s النهارده" % name,
              "url": url, "numberOfItems": len(offers[:30]),
              "itemListElement": [{"@type": "ListItem", "position": i + 1,
                                   "item": {"@type": "Product", "name": o["name_ar"],
                                            "offers": {"@type": "Offer", "price": "%.2f" % float(o["price"]),
                                                       "priceCurrency": "EGP",
                                                       "priceValidUntil": o["valid_to"],
                                                       "seller": {"@type": "Organization",
                                                                  "name": site.store_name(o["store"])}}}}
                                  for i, o in enumerate(offers[:30])]}
        b = [head(title, desc, path, ld=ld), '<body>', header_html(site), '<main>']
        b.append('<nav class="crumbs"><a href="/">الرئيسية</a> › <a href="/price/">أسعار النهارده</a> › <span>%s</span></nav>' % esc(name))
        b.append('<h1>سعر %s النهارده في مصر</h1>' % esc(name))
        if best:
            b.append('<div class="bestbox">أرخص سعر ساري النهارده: <b>%.2f ج</b> — %s من '
                     '<a href="/%s/">%s</a> <a class="mini" href="%s">صفحة العرض في المجلة</a></div>'
                     % (float(best["price"]), esc(best["name_ar"]),
                        site.store_dir.get(best["store"], best["store"]), esc(site.store_name(best["store"])),
                        esc(site.offer_link(best))))
        else:
            b.append('<div class="notice">مفيش عرض ساري لـ%s في المجلات الحالية. جرّب تاني بعد تحديث المجلات.</div>' % esc(name))
        b.append('<p class="meta">آخر تحديث: %s · الأسعار من مجلات العروض السارية النهارده (%d عرض).</p>'
                 % (esc(fmt_date(site.today)), len(offers)))
        if len(offers) > 1:
            hi = offers[-1]
            chains = len(set(o["store"] for o in offers))
            b.append('<p class="meta">بين %d سلسلة، الأسعار السارية من %.2f ج (%s) لـ%.2f ج (%s) '
                     'حسب العبوة والسلسلة.</p>'
                     % (chains, float(best["price"]), esc(site.store_name(best["store"])),
                        float(hi["price"]), esc(site.store_name(hi["store"]))))
        if offers:
            b.append('<table class="pt"><thead><tr><th>السلعة</th><th>السعر</th><th>كان</th>'
                     '<th>السلسلة</th><th>لحد</th><th>المجلة</th></tr></thead><tbody>')
            for o in offers[:30]:
                old = ('%.2f' % float(o["old_price"])) if float(o.get("old_price") or 0) > float(o["price"]) else "—"
                b.append('<tr><td>%s</td><td class="p">%.2f ج</td><td class="o">%s</td>'
                         '<td><a href="/%s/">%s</a></td><td>%s</td><td><a href="%s">صفحة العرض</a></td></tr>'
                         % (esc(o["name_ar"]), float(o["price"]), old,
                            site.store_dir.get(o["store"], o["store"]), esc(site.store_name(o["store"])),
                            esc(o["valid_to"]), esc(site.offer_link(o))))
            b.append('</tbody></table>')
        b.append('<p class="note">السعر من مجلة العروض وممكن يختلف في الفرع. راجع المتجر قبل الشراء.</p>')
        b.append('<h2 class="h2s">أسعار النهارده لباقي السلع</h2>' + price_chips())
        b.append('<p><a class="btn" href="%s">عروض %s</a></p>'
                 % (site.cat_path(cat), esc(site.cat_name(cat) or "")))
        b.append(seonav_html(site))
        b.append('</main>' + footer_html() + '</body></html>')
        if write_if_changed(os.path.join("price", slug, "index.html"), "".join(b)):
            changed.append(path)
        summary.append((slug, name, best, len(offers)))
    # index
    b = [head("أسعار النهارده: أرز، زيت، سكر، لبن، فراخ | الأوفر",
              "أرخص سعر النهارده لكل سلعة أساسية في مصر، من مجلات العروض السارية، محدث تلقائيا.",
              "/price/", ld={"@context": "https://schema.org", "@type": "CollectionPage",
                             "name": "أسعار النهارده", "url": BASE + "/price/", "inLanguage": "ar"}),
         '<body>', header_html(site), '<main>']
    b.append('<nav class="crumbs"><a href="/">الرئيسية</a> › <span>أسعار النهارده</span></nav>')
    b.append('<h1>أسعار النهارده في السوبر ماركت</h1>')
    b.append('<p>أرخص سعر ساري النهارده لكل سلعة أساسية، من مجلات العروض اللي على الموقع. '
             'الصفحة بتتحدث تلقائيا مع كل مجلة جديدة.</p>')
    b.append('<p class="meta">آخر تحديث: %s</p>' % esc(fmt_date(site.today)))
    b.append('<div class="grid">')
    for slug, name, best, n in summary:
        if best:
            b.append('<div class="card hasimg pcard"><a class="pname" href="/price/%s/">%s</a>'
                     '<div class="pr">%.2f ج</div><div class="meta">%s · <a href="/%s/">%s</a></div>'
                     '<div class="meta">%d عرض ساري</div></div>'
                     % (slug, esc(name), float(best["price"]), esc(best["name_ar"][:40]),
                        site.store_dir.get(best["store"], best["store"]), esc(site.store_name(best["store"])), n))
        else:
            b.append('<div class="card hasimg pcard"><a class="pname" href="/price/%s/">%s</a>'
                     '<div class="pr">—</div><div class="meta">مفيش عرض ساري</div></div>' % (slug, esc(name)))
    b.append('</div>')
    b.append(seonav_html(site))
    b.append('</main>' + footer_html() + '</body></html>')
    if write_if_changed(os.path.join("price", "index.html"), "".join(b)):
        changed.append("/price/")
    return changed, summary


# ---------------------------------------------------------------- search page
SEARCH_JS = r"""
(function(){
  var q = new URLSearchParams(location.search).get('q') || '';
  var input = document.getElementById('q');
  input.value = q;
  var out = document.getElementById('res'), stat = document.getElementById('stat');
  function norm(s){
    return String(s||'').replace(/[\u0640\u064b-\u0652]/g,'')
      .replace(/[أإآٱ]/g,'ا').replace(/ى/g,'ي').replace(/ئ/g,'ي').replace(/ؤ/g,'و').replace(/ة/g,'ه').toLowerCase();
  }
  var state = {list:[], shown:0};
  function link(o, F){
    var f = F[o.flyer_id];
    if(!f) return '/';
    var dir = o.store === 'awladragab' ? 'awlad-ragab' : o.store;
    return '/' + dir + '/' + String(f.id).split('-').pop() + '/#p' + (o.page||1);
  }
  function card(o, F){
    var u = o.img || '';
    return '<div class="card hasimg">' + (u ? '<div class="ph"><a href="'+link(o,F)+'"><img loading="lazy" decoding="async" src="'+u+'" alt=""></a></div>' : '') +
      '<h3><a href="'+link(o,F)+'">' + o.name_ar + '</a></h3>' +
      '<div class="pr">' + (+o.price).toFixed(2) + ' ج' + (+o.old_price > +o.price ? '<span class="old">' + (+o.old_price).toFixed(2) + '</span>' : '') + '</div>' +
      '<div class="meta">' + o.store_name + ' · حتى ' + o.valid_to + '</div>' +
      '<a class="catlink" href="/' + o.cat_path + '/">' + o.cat_name + '</a></div>';
  }
  function render(){
    var part = state.list.slice(state.shown, state.shown + 48);
    out.insertAdjacentHTML('beforeend', part.map(function(o){ return card(o, state.F); }).join(''));
    state.shown += part.length;
    document.getElementById('more').hidden = state.shown >= state.list.length;
  }
  document.getElementById('more').onclick = render;
  fetch('/data/offers.json').then(function(r){return r.json();}).then(function(d){
    var catPaths = {grocery:'grocery',oils:'oils',dairy:'dairy',drinks:'drinks',cleaning:'cleaning',sauces:'canned-sauces',frozen:'frozen',household:'household'};
    return Promise.all([d, fetch('/data/flyers.json').then(function(r){return r.json();}), fetch('/data/images.json').then(function(r){return r.json();}).catch(function(){return {};})]);
  }).then(function(res){
    var d = res[0], fly = res[1], IM = res[2] || {};
    var F = {}, FL = {}, SN = {}, CN = {};
    fly.flyers.forEach(function(f){ FL[f.id] = f; });
    fly.stores.forEach(function(s){ SN[s.id] = s.name_ar; });
    fly.categories.forEach(function(c){ CN[c.id] = c.name_ar; });
    var today = new Date().toLocaleDateString('en-CA', {timeZone:'Africa/Cairo'});
    var catPaths = {grocery:'grocery',oils:'oils',dairy:'dairy',drinks:'drinks',cleaning:'cleaning',sauces:'canned-sauces',frozen:'frozen',household:'household'};
    var nq = norm(q).trim().split(/\s+/).filter(Boolean);
    var list = [];
    d.offers.forEach(function(o){
      if (String(o.valid_to) < today) return;
      var f = FL[o.flyer_id]; if (!f) return;
      var n = norm(o.name_ar + ' ' + (o.brand||''));
      if (!nq.every(function(w){ return n.indexOf(w) >= 0; })) return;
      var page = f.pages && f.pages[Math.min(f.pages.length-1, Math.max(0,(o.page||1)-1))];
      list.push({id:o.id, name_ar:o.name_ar, price:o.price, old_price:o.old_price, valid_to:o.valid_to,
                 store:o.store, flyer_id:o.flyer_id, page:o.page,
                 store_name: SN[o.store] || o.store,
                 cat_path: catPaths[o.category] || 'grocery',
                 cat_name: CN[o.category] || '',
                 discount_pct: (+o.old_price > +o.price) ? Math.round((o.old_price - o.price) / o.old_price * 100) : 0,
                 img: (function(u){ if(!u) return ''; return (u.indexOf('http') === 0 || u.charAt(0) === '/') ? u : '/' + u; })(IM[o.id] || page)});
    });
    list.sort(function(a,b){ return (b.discount_pct||0)-(a.discount_pct||0) || a.price-b.price; });
    state.list = list; state.F = FL;
    if (!nq.length) { stat.textContent = 'اكتب اسم سلعة فوق، مثلا: أرز، لبن، بامبرز، زيت.'; return; }
    stat.textContent = list.length ? ('لقينا ' + list.length + ' عرض ساري لـ«' + q + '»') : ('مفيش عرض ساري لـ«' + q + '» في المجلات الحالية. جرّب كلمة أقصر.');
    render();
  }).catch(function(){ stat.textContent = 'حصلت مشكلة في تحميل العروض. جرّب تحديث الصفحة.'; });
})();
"""


def build_search_page(site):
    title = "ابحث في عروض السوبر ماركت | الأوفر"
    desc = "ابحث في كل عروض السوبر ماركت السارية النهارده في مصر: أرز، زيت، لبن، منظفات وأكتر."
    b = [head(title, desc, "/search/", noindex=True), '<body>', header_html(site), '<main>']
    b.append('<h1>ابحث في العروض</h1>')
    b.append('<form class="sform big" action="/search/" method="get" role="search">'
             '<input id="q" type="search" name="q" placeholder="اكتب اسم سلعة: أرز، لبن، بامبرز" aria-label="بحث">'
             '<button type="submit">بحث</button></form>')
    b.append('<p id="stat" class="meta">بيبحث في العروض السارية النهارده بس.</p>')
    b.append('<div id="res" class="grid"></div><p><button id="more" class="btn" type="button" hidden>شوف باقي النتائج</button></p>')
    b.append(price_chips())
    b.append(seonav_html(site))
    b.append('</main>' + footer_html())
    b.append('<script>' + SEARCH_JS + '</script></body></html>')
    return write_if_changed(os.path.join("search", "index.html"), "".join(b))


# ---------------------------------------------------------------- post-process
CARD_OPEN = re.compile(r'<div class="card[^"]*"')


def card_spans(s, start=0, end=None):
    spans = []
    i = start
    end = len(s) if end is None else end
    while True:
        m = CARD_OPEN.search(s, i, end)
        if not m:
            break
        j = m.end()
        depth = 1
        while depth > 0:
            mm = re.compile(r'<div\b|</div>').search(s, j, end)
            if not mm:
                return spans
            if mm.group(0) == '</div>':
                depth -= 1
            else:
                depth += 1
            j = mm.end()
        spans.append((m.start(), j))
        i = j
    return spans


def first_grid_span(s):
    m = re.search(r'<div class="grid[^"]*">', s)
    if not m:
        return None
    depth = 0
    j = m.start()
    pat = re.compile(r'<div\b|</div>')
    while True:
        mm = pat.search(s, j)
        if not mm:
            return None
        depth += -1 if mm.group(0) == '</div>' else 1
        j = mm.end()
        if depth == 0:
            return (m.start(), j)


def parse_card(card):
    name = re.search(r'<h3>(.*?)</h3>', card, re.S)
    price = re.search(r'<div class="pr">([\d.]+)', card)
    store = re.search(r'<div class="meta"><a href="/([a-z-]+)/">', card)
    if not (name and price and store):
        return None
    nm = re.sub(r'<[^>]+>', '', name.group(1))
    nm = (nm.replace("&amp;", "&").replace("&quot;", '"').replace("&lt;", "<")
          .replace("&gt;", ">").replace("&#39;", "'").replace("&nbsp;", " ")).strip()
    return {"name": nm, "price": round(float(price.group(1)), 2), "dir": store.group(1)}


def transform_card(site, card, feat):
    info = parse_card(card)
    if not info:
        return card
    sid = site.dir_store.get(info["dir"])
    offer = site.by_key.get((sid, info["name"], info["price"])) if sid else None
    if offer:
        url = esc(site.offer_link(offer))
        # grey placeholder icon -> the flyer page image the offer came from
        if feat.get("noicon", True) and 'nophoto' in card:
            img = site.offer_img(offer)
            if img:
                card = re.sub(
                    r'<div class="ph nophoto"[^>]*>.*?</div>',
                    lambda m: ('<div class="ph pageimg"><a href="%s"><img loading="lazy" decoding="async" '
                               'src="%s" alt="%s - %s"></a></div>'
                               % (url, esc(url_of(img)), esc(offer["name_ar"]),
                                  esc(site.store_name(offer["store"])))),
                    card, count=1, flags=re.S)
        if feat.get("cards", True) and '<div class="ph"><img' in card:
            card = re.sub(r'(<div class="ph">)(<img[^>]*>)(</div>)',
                          lambda m: m.group(1) + '<a href="%s">%s</a>' % (url, m.group(2)) + m.group(3),
                          card, count=1, flags=re.S)
        card = re.sub(r'<h3>(.*?)</h3>', lambda m: '<h3><a href="%s">%s</a></h3>' % (url, m.group(1)),
                      card, count=1, flags=re.S)
    if (feat.get("cards", True) and 'class="catlink"' not in card and offer
            and offer.get("category") in site.cat_by_id):
        card = card[:-len('</div>')] + ('<a class="catlink" href="%s">%s</a>'
                                        % (site.cat_path(offer["category"]),
                                           esc(site.cat_name(offer["category"])))) + '</div>'
    return card


def alternatives_block(site, store):
    """Cheapest live offer per category from other chains, for a chain with no live flyer."""
    cats = set()
    for o in site.offers_doc["offers"]:
        if o["store"] == store:
            cats.add(o.get("category"))
    best = {}
    for o in site.offers_doc["offers"]:
        if o["store"] == store or not site.live(o):
            continue
        c = o.get("category")
        if c not in cats:
            continue
        if c not in best or float(o["price"]) < float(best[c]["price"]):
            best[c] = o
    if not best:
        return ""
    picks = sorted(best.values(), key=lambda o: float(o["price"]))[:8]
    out = ['<section class="alts"><h2>أرخص نفس الحاجات في السلاسل التانية</h2>',
           '<p class="meta">مفيش مجلة سارية لـ%s النهارده، دي أرخص العروض السارية في نفس الأقسام عند سلاسل تانية.</p>'
           % esc(site.store_name(store)), '<div class="grid">']
    for o in picks:
        out.append(offer_card(site, o, link=site.offer_link(o), img_link=site.offer_link(o)))
    out.append('</div></section>')
    return "".join(out)


def flyers_block(site, store):
    fl = site.flyers_by_store.get(store, [])
    if not fl:
        return ""
    fl = sorted(fl, key=lambda x: (not site.live(x), x["valid_from"]), reverse=False)
    out = ['<section class="flyerblock"><h2>مجلات %s (لينك لكل مجلة)</h2><div class="flyernav">'
           % esc(site.store_name(store))]
    for f in fl[:14]:
        out.append('<a class="chip%s" href="%s">%s — %s</a>'
                   % ("" if site.live(f) else " exp", site.flyer_path(f),
                      esc(fmt_date(f["valid_from"])), esc(fmt_date(f["valid_to"]))))
    out.append('</div></section>')
    return "".join(out)


def enhance_page(site, relpath, kind, store=None):
    full = os.path.join(ROOT, relpath)
    if not os.path.exists(full):
        return False
    with open(full, encoding="utf-8") as f:
        src = f.read()
    if MARK in src or '<div class="card' not in src:
        return False
    s = src
    # 1. stylesheet
    if '/site.css' not in s and '</head>' in s:
        s = s.replace('</head>', '<link rel="stylesheet" href="/site.css"></head>', 1)
    # 2. search box + price link in the header
    feat = site.feat
    if ('class="sform"' not in s and '</header>' in s
            and (feat.get("search") or feat.get("prices"))):
        tools = '<div class="tools">'
        if feat.get("search"):
            tools += ('<form class="sform" action="/search/" method="get" role="search">'
                      '<input type="search" name="q" placeholder="ابحث عن سلعة: أرز، لبن، بامبرز" '
                      'aria-label="بحث في العروض"><button type="submit">بحث</button></form>')
        if feat.get("prices"):
            tools += '<a class="todaybtn" href="/price/">أسعار النهارده</a>'
        tools += '</div>'
        s = s.replace('</header>', tools + '</header>', 1)
    # 3. offer cards -> flyer page links + category link
    spans = card_spans(s)
    for (a, b) in reversed(spans):
        s = s[:a] + transform_card(site, s[a:b], feat) + s[b:]
    # 4. chain with no live flyer -> alternatives block
    if feat.get("alts") and kind == "store" and store and not site.live_flyers(store):
        block = alternatives_block(site, store)
        if block:
            m = re.search(r'</h1>', s)
            if m:
                s = s[:m.end()] + block + s[m.end():]
    # 5. flyer links block (internal linking + shareable link per flyer)
    if feat.get("flyers") and kind == "store" and store:
        block = flyers_block(site, store)
        if block:
            m = re.search(r'</main>', s)
            if m:
                s = s[:m.start()] + block + s[m.start():]
    # 6. collapse long grids: first 72 cards, rest behind "شوف الباقي"
    g = first_grid_span(s)
    spans = [sp for sp in card_spans(s) if g and g[0] <= sp[0] < g[1]]
    if feat.get("collapse") and len(spans) > 80:
        keep = 72
        cut = spans[keep][0]
        last_end = spans[-1][1]
        n_rest = len(spans) - keep
        s = (s[:cut] + '</div><details class="more"><summary>شوف باقي العروض (%d)</summary><div class="grid">'
             % n_rest + s[cut:last_end] + '</div></details>' + s[last_end:])
    s = s.replace('</body>', MARK + '</body>', 1)
    return write_if_changed(relpath, s)


def enhance_home(site):
    """The homepage is client-rendered by app.js; it only needs the extra stylesheet."""
    p = os.path.join(ROOT, "index.html")
    if not os.path.exists(p):
        return False
    with open(p, encoding="utf-8") as f:
        s = f.read()
    if "/site.css" in s or "</head>" not in s:
        return False
    return write_if_changed("index.html", s.replace("</head>", '<link rel="stylesheet" href="/site.css"></head>', 1))


def enhance_all(site):
    changed = []
    for sid, d in site.store_dir.items():
        p = os.path.join(d, "index.html")
        if os.path.exists(os.path.join(ROOT, p)) and enhance_page(site, p, "store", sid):
            changed.append("/%s/" % d)
    for cid, cdir in CATDIR.items():
        p = os.path.join(cdir, "index.html")
        if os.path.exists(os.path.join(ROOT, p)) and enhance_page(site, p, "category"):
            changed.append("/%s/" % cdir)
    return changed


# ---------------------------------------------------------------- internal links
LINKS_MARK = "<!--ALW-LINKS-->"


def latest_per_store_block(site):
    """One chip per chain pointing at its newest live flyer.

    Every chain and category page carries it, so every live magazine page picks
    up inbound links from the whole site instead of only from its own chain page.
    """
    newest = {}
    for f in site.flyers:
        if not site.live(f):
            continue
        cur = newest.get(f["store"])
        if cur is None or f["valid_from"] > cur["valid_from"]:
            newest[f["store"]] = f
    # a thin flyer is noindex: prefer the newest magazine that is worth indexing
    for sid, f in list(newest.items()):
        if not site.flyer_thin(f):
            continue
        better = [x for x in site.flyers
                  if x["store"] == sid and site.live(x) and not site.flyer_thin(x)]
        if better:
            newest[sid] = sorted(better, key=lambda x: x["valid_from"])[-1]
    if not newest:
        return ""
    order = [s["id"] for s in site.stores if s["id"] in newest]
    out = ['<section class="latest">' + LINKS_MARK,
           '<h2>أحدث مجلة في كل سلسلة</h2>',
           '<p class="meta">لينك مباشر لآخر مجلة نزلت في كل سوبر ماركت.</p><div class="flyernav">']
    for sid in order:
        f = newest[sid]
        out.append('<a class="chip" href="%s">%s — %s</a>'
                   % (site.flyer_path(f), esc(site.store_name(sid)), esc(fmt_date(f["valid_from"]))))
    out.append('</div></section>')
    return "".join(out)


def add_latest_links(site):
    """Insert the newest-flyer-per-chain block into chain and category pages."""
    block = latest_per_store_block(site)
    if not block:
        return []
    changed = []
    dirs = [d for d in site.store_dir.values()] + [c for c in CATDIR.values()]
    for d in dirs:
        rel = os.path.join(d, "index.html")
        full = os.path.join(ROOT, rel)
        if not os.path.exists(full):
            continue
        with open(full, encoding="utf-8") as fh:
            s = fh.read()
        if "</main>" not in s:
            continue
        if LINKS_MARK in s:
            s2 = re.sub(r'<section class="latest">.*?</section>', lambda m: block, s, count=1, flags=re.S)
        else:
            s2 = s.replace("</main>", block + "</main>", 1)
        if s2 != s and write_if_changed(rel, s2):
            changed.append("/%s/" % d)
    return changed


# ---------------------------------------------------------------- structured data
DATASET_MARK = "<!--ALW-NODATASET-->"


def drop_unlicensed_dataset(site):
    """Drop Dataset entities that describe a dataset the site does not publish.

    Search Console reports them as incomplete (missing license), and the page is
    a daily price article, not a published, licensed dataset. If the site ever
    publishes a machine-readable feed, Dataset can come back with a real
    distribution URL and a license we can actually assert.
    """
    changed = []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ("assets", "data", "tools", ".git")]
        for fn in files:
            if not fn.endswith(".html"):
                continue
            full = os.path.join(root, fn)
            with open(full, encoding="utf-8") as fh:
                s = fh.read()
            if '"Dataset"' not in s or DATASET_MARK in s:
                continue

            def clean(node):
                if isinstance(node, dict):
                    if node.get("@type") == "Dataset":
                        return None
                    out = {}
                    for k, v in node.items():
                        cv = clean(v)
                        if cv is not None:
                            out[k] = cv
                    return out
                if isinstance(node, list):
                    return [x for x in (clean(v) for v in node) if x is not None]
                return node

            def strip(m):
                try:
                    doc = json.loads(m.group(1))
                except Exception:
                    return m.group(0)
                doc = clean(doc)
                if doc is None:
                    return ""
                return ('<script type="application/ld+json">'
                        + json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
                        + '</script>')

            s2 = re.sub(r'<script type="application/ld\+json">(.*?)</script>', strip, s, flags=re.S)
            if s2 == s:
                continue
            s2 = (s2.replace("</head>", DATASET_MARK + "</head>", 1)
                  if "</head>" in s2 else s2 + DATASET_MARK)
            rel = os.path.relpath(full, ROOT)
            if write_if_changed(rel, s2):
                changed.append("/" + rel.replace(os.sep, "/").replace("index.html", ""))
    return changed


# ---------------------------------------------------------------- sitemap
def build_sitemap(site):
    path = os.path.join(ROOT, "sitemap.xml")
    urls = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            urls = re.findall(r"<loc>([^<]+)</loc>", f.read())
    seen = set(urls)
    def add(u):
        if u not in seen:
            seen.add(u)
            urls.append(u)
    expired = set(site.flyer_url(f) for f in site.flyers if not site.live(f))
    if expired:
        urls = [u for u in urls if u not in expired]
        seen = set(urls)
    for f in site.flyers:
        if site.live(f):
            add(site.flyer_url(f))
    add(BASE + "/price/")
    for slug, _n, _k, _x, _c in STAPLES:
        add(BASE + "/price/%s/" % slug)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        if u.rstrip("/").endswith("/search"):
            continue
        out.append("<url><loc>%s</loc><lastmod>%s</lastmod></url>" % (u, site.today))
    out.append("</urlset>")
    return write_if_changed("sitemap.xml", "\n".join(out) + "\n")


# ---------------------------------------------------------------- main
def clean_stale_prices(site):
    """Remove price pages for staples that are no longer listed."""
    base = os.path.join(ROOT, "price")
    if not os.path.isdir(base):
        return []
    keep = set(s[0] for s in STAPLES)
    gone = []
    for name in os.listdir(base):
        full = os.path.join(base, name)
        if os.path.isdir(full) and name not in keep:
            for f in os.listdir(full):
                os.remove(os.path.join(full, f))
            os.rmdir(full)
            gone.append("/price/%s/" % name)
    return gone


def main():
    site = Site()
    site.feat = features()
    feat = site.feat
    changed = []
    summary = []
    if feat.get("flyers"):
        changed += build_flyer_pages(site)
        changed += build_orphan_flyer_pages(site)
    if feat.get("prices"):
        changed += clean_stale_prices(site)
        price_changed, summary = build_price_pages(site)
        changed += price_changed
    if feat.get("search") and build_search_page(site):
        changed.append("/search/")
    changed += enhance_all(site)
    changed += add_latest_links(site)
    changed += drop_unlicensed_dataset(site)
    if enhance_home(site):
        changed.append("/")
    if (feat.get("flyers") or feat.get("prices")) and build_sitemap(site):
        changed.append("sitemap.xml")
    print("features: %s" % json.dumps(feat, sort_keys=True))
    print("today: %s  flyers: %d  offers: %d" % (site.today, len(site.flyers), len(site.offers_doc["offers"])))
    print("changed (%d): %s" % (len(changed), ", ".join(changed[:40]) + (" ..." if len(changed) > 40 else "")))
    for slug, name, best, n in summary:
        if best:
            print("  %-13s %-12s %8.2f  %-12s (%d offers)" % (slug, name, float(best["price"]),
                                                              site.store_name(best["store"]), n))
        else:
            print("  %-13s %-12s %8s  (%d offers)" % (slug, name, "-", n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
