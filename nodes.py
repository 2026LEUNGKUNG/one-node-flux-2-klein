import os
import json
import glob
import time
import uuid
import subprocess
import shutil
import zipfile
import io as _fk_io
from pathlib import Path
import folder_paths
from aiohttp import web
from server import PromptServer

NODE_DIR = os.path.dirname(os.path.abspath(__file__))

# Make the cutout (rembg) models self-contained inside this ComfyUI portable
# folder. rembg resolves its model root from REMBG_HOME (or U2NET_HOME), then
# looks in <root>/models/<name>/. The ONNX weights were copied to
# ComfyUI/models/rembg/models/<name>/, so pointing REMBG_HOME at that folder
# makes the portable package work on any machine without re-downloading and
# without relying on ~/.rembg. We only set it when the user has not configured
# a home themselves, and never override an existing U2NET_HOME.
def _ensure_rembg_home():
    try:
        if os.environ.get("U2NET_HOME"):
            return
        _rembg_root = os.path.join(folder_paths.models_dir, "rembg")
        if os.path.isdir(_rembg_root):
            os.environ.setdefault("REMBG_HOME", _rembg_root)
    except Exception:
        pass
_ensure_rembg_home()
CONFIG_PATH = os.path.join(NODE_DIR, 'config.json')
SUBFOLDER = "one-node-flux-2-klein"

# User config lives outside the node folder so it survives reinstalls / git pull.
USER_CONFIG_DIR = os.path.join(folder_paths.get_user_directory(), "default", SUBFOLDER)
USER_CONFIG_PATH = os.path.join(USER_CONFIG_DIR, "config.json")


def _favorites_path():
    return os.path.join(NODE_DIR, "favorites.json")


def _load_favorites():
    path = _favorites_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return set(data) if isinstance(data, list) else set()
        except Exception:
            return set()
    # First run: build index by scanning existing sidecar JSONs (both locations)
    favs = set()
    try:
        subf_dir = os.path.join(_get_output_dir(), SUBFOLDER)
        if os.path.isdir(subf_dir):
            scan_dirs = [subf_dir, os.path.join(subf_dir, "metadata")]
            for d in scan_dirs:
                if not os.path.isdir(d):
                    continue
                for jf in glob.glob(os.path.join(d, "*.json")):
                    try:
                        with open(jf, "r", encoding="utf-8") as f:
                            md = json.load(f)
                        if md.get("favorite") is True:
                            png = os.path.splitext(os.path.basename(jf))[0] + ".png"
                            favs.add(png)
                    except Exception:
                        pass
        if favs:
            _save_favorites(favs)
    except Exception:
        pass
    return favs


def _save_favorites(favset):
    path = _favorites_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(favset), f, ensure_ascii=False, indent=2)


def _favorites_add(filename):
    favs = _load_favorites()
    favs.add(filename)
    _save_favorites(favs)


def _favorites_remove(filename):
    favs = _load_favorites()
    favs.discard(filename)
    _save_favorites(favs)



def _safe_resolve_output_path(output_dir, subfolder="", filename=""):
    base = Path(output_dir).resolve()
    target = base
    if subfolder:
        target = target / subfolder
    if filename:
        target = target / filename
    target = target.resolve()
    try:
        target.relative_to(base)
    except Exception:
        raise ValueError("invalid path")
    return str(target)


def _safe_resolve_input_path(filename=""):
    base = Path(folder_paths.get_input_directory()).resolve()
    target = (base / filename).resolve()
    try:
        target.relative_to(base)
    except Exception:
        raise ValueError("invalid input path")
    return str(target)


def _file_key(filename, subfolder=""):
    return f"{subfolder}/{filename}" if subfolder else filename


def _load_builtin_config():
    """Read-only defaults shipped with the node. Never written to."""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _load_user_config():
    """User edits, stored outside the node folder so they survive reinstalls."""
    try:
        with open(USER_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _merge_discover(builtin, user):
    """Deep-merge discover_prompts so users see BOTH new built-in presets and
    their own. Built-in items first; user items appended/override by label."""
    out = json.loads(json.dumps(builtin or {}))  # deep copy
    for pill, udata in (user or {}).items():
        if not isinstance(udata, dict) or "categories" not in udata:
            out[pill] = udata
            continue
        if udata.get("_full"):
            out[pill] = {"categories": json.loads(json.dumps(udata.get("categories", [])))}
            continue
        bcats = (out.get(pill) or {}).get("categories", [])
        by_cat = {c.get("cat"): c for c in bcats}
        for ucat in udata.get("categories", []):
            name = ucat.get("cat")
            if name in by_cat:
                items = by_cat[name].setdefault("items", [])
                labels = {it.get("label") for it in items}
                for uit in ucat.get("items", []):
                    if uit.get("label") in labels:
                        for i, it in enumerate(items):
                            if it.get("label") == uit.get("label"):
                                items[i] = uit
                                break
                    else:
                        items.append(uit)
            else:
                bcats.append(ucat)
                by_cat[name] = ucat
        out.setdefault(pill, {})["categories"] = bcats
    return out


def _load_config():
    builtin = _load_builtin_config()
    user = _load_user_config()
    merged = dict(builtin)
    merged.update(user)  # user wins for simple keys
    # discover_prompts gets a deep merge so new built-in presets stay visible
    merged["discover_prompts"] = _merge_discover(
        builtin.get("discover_prompts"), user.get("discover_prompts")
    )
    return merged


def _diff_discover(builtin, incoming):
    """Return only user-added/changed discover items, so the user file does not
    freeze a copy of the built-ins (which would hide future built-in presets)."""
    diff = {}
    for pill, idata in (incoming or {}).items():
        if not isinstance(idata, dict) or "categories" not in idata:
            diff[pill] = idata
            continue
        bcats_list = (builtin.get(pill) or {}).get("categories", [])
        bcats = {c.get("cat"): {it.get("label"): it for it in c.get("items", [])}
                 for c in bcats_list}
        icats = idata.get("categories", [])
        bnames = [c.get("cat") for c in bcats_list]
        inames = [c.get("cat") for c in icats]
        if bnames != inames:
            diff[pill] = {"_full": True, "categories": json.loads(json.dumps(icats))}
            continue
        out_cats = []
        for icat in icats:
            name = icat.get("cat")
            bitems = bcats.get(name, {})
            new_items = [it for it in icat.get("items", [])
                         if bitems.get(it.get("label")) != it]
            if new_items:
                out_cats.append({"cat": name, "items": new_items})
        if out_cats:
            diff[pill] = {"categories": out_cats}
    return diff


def _save_config(patch):
    """Write user edits to the user folder only. Repo config.json is never touched."""
    user = _load_user_config()
    builtin = _load_builtin_config()
    for k, v in patch.items():
        if k == "discover_prompts":
            user[k] = _diff_discover(builtin.get("discover_prompts", {}), v)
        else:
            user[k] = v
    os.makedirs(USER_CONFIG_DIR, exist_ok=True)
    with open(USER_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(user, f, ensure_ascii=False, indent=2)


def _get_output_dir():
    try:
        return str(Path(folder_paths.get_output_directory()).resolve())
    except Exception:
        return str(Path(os.path.join(os.path.dirname(NODE_DIR), "output")).resolve())


def _find_ffmpeg():
    try:
        from custom_nodes.ComfyUI_VideoHelperSuite.videohelpersuite.utils import ffmpeg_path
        if os.path.isfile(ffmpeg_path):
            return ffmpeg_path
    except Exception:
        pass
    try:
        import custom_nodes.ComfyUI_VideoHelperSuite.videohelpersuite.ffmpeg_path as vhs_fp
        p = vhs_fp.get_ffmpeg_path() if hasattr(vhs_fp, 'get_ffmpeg_path') else getattr(vhs_fp, 'ffmpeg_path', '')
        if p and os.path.isfile(p):
            return p
    except Exception:
        pass
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    root = NODE_DIR
    for _ in range(6):
        if os.path.isdir(os.path.join(root, "custom_nodes")):
            break
        root = os.path.dirname(root)
    for vhs_name in ["ComfyUI-VideoHelperSuite", "ComfyUI_VideoHelperSuite", "comfyui-videohelpersuite"]:
        vhs_dir = os.path.join(root, "custom_nodes", vhs_name)
        if os.path.isdir(vhs_dir):
            for r2, _, files in os.walk(vhs_dir):
                if exe in files:
                    return os.path.join(r2, exe)
    portable = os.path.dirname(root)
    for candidate in [os.path.join(portable, exe), os.path.join(root, exe), os.path.join(portable, "bin", exe)]:
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which("ffmpeg")
    if found:
        return found
    return None


_ffmpeg_path = None


def _ff():
    global _ffmpeg_path
    if _ffmpeg_path is None:
        _ffmpeg_path = _find_ffmpeg() or ""
    return _ffmpeg_path or None


def _meta_dir(image_path):
    """Returns the metadata/ subdirectory for the folder containing image_path."""
    return os.path.join(os.path.dirname(image_path), "metadata")


def _meta_path(image_path):
    """New canonical location: <image_dir>/metadata/<basename>.json"""
    fname = os.path.splitext(os.path.basename(image_path))[0] + ".json"
    return os.path.join(_meta_dir(image_path), fname)


def _meta_path_legacy(image_path):
    """Old location: <image_dir>/<basename>.json (sidecar next to image)"""
    base, _ = os.path.splitext(image_path)
    return base + ".json"


def _migrate_meta_sidecars():
    """One-time migration: move *.json sidecars next to PNGs into metadata/ subdir."""
    try:
        subf_dir = os.path.join(_get_output_dir(), SUBFOLDER)
        if not os.path.isdir(subf_dir):
            return
        meta_dir = os.path.join(subf_dir, "metadata")
        os.makedirs(meta_dir, exist_ok=True)
        moved = 0
        for jf in glob.glob(os.path.join(subf_dir, "*.json")):
            basename = os.path.basename(jf)
            dest = os.path.join(meta_dir, basename)
            if not os.path.exists(dest):
                try:
                    shutil.move(jf, dest)
                    moved += 1
                except Exception as e:
                    print(f"[FluxKlein] migrate sidecar {basename}: {e}")
            else:
                try:
                    os.remove(jf)
                except Exception:
                    pass
        if moved:
            print(f"[FluxKlein] Migrated {moved} metadata sidecar(s) to metadata/")
    except Exception as e:
        print(f"[FluxKlein] migrate_meta_sidecars error: {e}")


# â”€â”€ PNG tEXt chunk helpers (no external deps) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def _png_embed_meta(png_path, meta_dict):
    """Embed metadata JSON into a PNG file as a tEXt chunk with keyword 'Comment'."""
    import struct, zlib
    try:
        with open(png_path, "rb") as f:
            data = f.read()
        if data[:8] != b'\x89PNG\r\n\x1a\n':
            return False
        meta_json = json.dumps(meta_dict, ensure_ascii=False, separators=(',', ':'))
        keyword = b'Comment'
        text_data = keyword + b'\x00' + meta_json.encode('utf-8')
        crc = zlib.crc32(b'tEXt' + text_data) & 0xFFFFFFFF
        chunk = struct.pack('>I', len(text_data)) + b'tEXt' + text_data + struct.pack('>I', crc)
        # Insert after IHDR chunk (first chunk after signature)
        sig = data[:8]
        # Find position after IHDR
        pos = 8
        ihdr_len = struct.unpack('>I', data[8:12])[0]
        pos += 12 + ihdr_len  # skip length(4) + type(4) + data + crc(4)
        # Strip existing tEXt Comment chunks to avoid duplicates
        new_body = bytearray()
        i = 8
        while i < len(data) - 4:
            try:
                clen = struct.unpack('>I', data[i:i+4])[0]
                ctype = data[i+4:i+8]
                if ctype == b'tEXt':
                    chunk_data = data[i+8:i+8+clen]
                    if chunk_data.startswith(b'Comment\x00'):
                        i += 12 + clen
                        continue
                new_body += data[i:i+12+clen]
                if ctype == b'IEND':
                    break
                i += 12 + clen
            except Exception:
                new_body += data[i:]
                break
        # Build final PNG: sig + IHDR + tEXt chunk + rest
        # Re-parse IHDR from new_body
        final = bytearray(sig)
        j = 0
        inserted = False
        while j < len(new_body):
            try:
                clen = struct.unpack('>I', bytes(new_body[j:j+4]))[0]
                ctype = new_body[j+4:j+8]
                final += new_body[j:j+12+clen]
                j += 12 + clen
                if not inserted and ctype == b'IHDR':
                    final += chunk
                    inserted = True
            except Exception:
                final += new_body[j:]
                break
        if not inserted:
            final += chunk
        tmp = png_path + ".fkmeta.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(final)
            # On Windows, the PNG may still be held by ComfyUI's SaveImage node briefly.
            # Retry os.replace up to 5 times with short delays before giving up.
            import time
            for attempt in range(5):
                try:
                    os.replace(tmp, png_path)
                    break
                except OSError:
                    if attempt == 4:
                        raise
                    time.sleep(0.3)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        return True
    except Exception as e:
        print(f"[FluxKlein] png_embed_meta error: {e}")
        return False


def _png_read_meta(png_path):
    """Read metadata JSON from PNG tEXt Comment chunk."""
    import struct
    try:
        with open(png_path, "rb") as f:
            data = f.read()
        if data[:8] != b'\x89PNG\r\n\x1a\n':
            return None
        i = 8
        while i < len(data) - 4:
            try:
                clen = struct.unpack('>I', data[i:i+4])[0]
                ctype = data[i+4:i+8]
                if ctype == b'tEXt':
                    chunk_data = data[i+8:i+8+clen]
                    if chunk_data.startswith(b'Comment\x00'):
                        raw = chunk_data[8:].decode('utf-8', errors='replace')
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            return parsed
                if ctype == b'IEND':
                    break
                i += 12 + clen
            except Exception:
                break
        return None
    except Exception as e:
        print(f"[FluxKlein] png_read_meta error: {e}")
        return None


def _read_json_meta(image_path):
    """Read metadata: try PNG tEXt chunk first, then metadata/ sidecar, then legacy sidecar."""
    _VALID = ("v", "prompt", "w", "h", "mode", "favorite", "favourite")
    # 1. PNG tEXt chunk
    if image_path.lower().endswith('.png') and os.path.exists(image_path):
        meta = _png_read_meta(image_path)
        if meta and isinstance(meta, dict) and any(k in meta for k in _VALID):
            return meta
    # 2. metadata/ subdir sidecar
    for mp in (_meta_path(image_path), _meta_path_legacy(image_path)):
        if not os.path.exists(mp):
            continue
        try:
            with open(mp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and any(k in data for k in _VALID):
                return data
        except Exception as e:
            print(f"[FluxKlein] read_json_meta error: {e}")
    return None


def _write_json_meta(image_path, meta_dict):
    """Write metadata: embed into PNG tEXt chunk (primary) + metadata/ sidecar (fallback)."""
    ok_png = False
    if image_path.lower().endswith('.png') and os.path.exists(image_path):
        orig_mtime = os.path.getmtime(image_path)
        ok_png = _png_embed_meta(image_path, meta_dict)
        if ok_png:
            try:
                os.utime(image_path, (orig_mtime, orig_mtime))
            except Exception:
                pass
            print(f"[FluxKlein] Meta embedded in PNG: {os.path.basename(image_path)}")
    # Also write JSON sidecar into metadata/ subdir
    mp = _meta_path(image_path)
    tmp = mp + ".tmp"
    try:
        os.makedirs(os.path.dirname(mp), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta_dict, f, ensure_ascii=False, indent=2)
        os.replace(tmp, mp)
        return True
    except Exception as e:
        print(f"[FluxKlein] write_json_meta error: {e}")
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
        return ok_png  # return True if at least PNG embed succeeded


def _serve_json(filename):
    async def handler(request):
        path = os.path.join(NODE_DIR, filename)
        if not os.path.exists(path):
            return web.Response(status=404, text=f"{filename} not found")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return web.json_response(data)
    return handler


PromptServer.instance.routes.get("/flux_klein/workflow_t2i")(_serve_json("workflows/t2i_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_edit")(_serve_json("workflows/edit_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_inpaint")(_serve_json("workflows/inpaint_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_outpaint")(_serve_json("workflows/outpaint_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_faceswap")(_serve_json("workflows/faceswap_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_pose")(_serve_json("workflows/pose_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_upscale")(_serve_json("workflows/upscale_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_upscale_vosr2")(_serve_json("workflows/upscale_vosr2_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_upscale_ksr")(_serve_json("workflows/upscale_ksr_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_remove_bg")(_serve_json("workflows/remove_bg_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_depth")(_serve_json("workflows/depth_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_product")(_serve_json("workflows/product_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_pose_transfer")(_serve_json("workflows/pose_transfer_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_scene_transfer")(_serve_json("workflows/scene_transfer_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_style_transfer")(_serve_json("workflows/style_transfer_workflow.json"))
PromptServer.instance.routes.get("/flux_klein/workflow_white_cutout")(_serve_json("workflows/white_cutout_workflow.json"))


@PromptServer.instance.routes.get("/flux_klein/bgremoval_models")
async def get_bgremoval_models(request):
    """Scan models/background_removal/ for all model files."""
    exts = [".safetensors", ".onnx", ".pt", ".pth"]
    found = []
    # Try via folder_paths first (same mechanism as other model scans)
    try:
        bases = folder_paths.get_folder_paths("background_removal")
        for base in bases:
            if os.path.isdir(base):
                for fn in os.listdir(base):
                    if any(fn.lower().endswith(e) for e in exts):
                        found.append(fn)
    except Exception:
        pass
    # Fallback: scan models/background_removal/ relative to ComfyUI root
    if not found:
        try:
            models_dir = folder_paths.models_dir
        except Exception:
            models_dir = os.path.join(os.path.dirname(os.path.dirname(NODE_DIR)), "models")
        bg_dir = os.path.join(models_dir, "background_removal")
        if os.path.isdir(bg_dir):
            for fn in os.listdir(bg_dir):
                if any(fn.lower().endswith(e) for e in exts):
                    found.append(fn)
    found = sorted(set(found))
    return web.json_response({"models": found})


FK_REPO_RAW = "https://raw.githubusercontent.com/2026LEUNGKUNG/one-node-flux-2-klein/main/web/one_node_flux_2_klein.js"
FK_REPO_URL = "https://github.com/2026LEUNGKUNG/one-node-flux-2-klein"


def _fk_local_version():
    import re as _re
    try:
        _jp = os.path.join(NODE_DIR, "web", "one_node_flux_2_klein.js")
        with open(_jp, "r", encoding="utf-8", errors="ignore") as _f:
            _head = _f.read(4096)
        _m = _re.search(r'const FK_VERSION = "([^"]+)"', _head)
        return _m.group(1) if _m else ""
    except Exception:
        return ""


def _fk_ver_key(v):
    parts = str(v).strip().split(".")
    key = []
    for x in parts[:4]:
        num = ""
        for ch in x:
            if ch.isdigit():
                num += ch
            else:
                break
        key.append(int(num) if num else 0)
    while len(key) < 4:
        key.append(0)
    return key


@PromptServer.instance.routes.get("/flux_klein/check_update")
async def check_update_route(request):
    import aiohttp
    import re as _re
    local = _fk_local_version()
    try:
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=20)) as sess:
            async with sess.get(FK_REPO_RAW) as resp:
                if resp.status != 200:
                    return web.json_response({"ok": False, "error": "HTTP %s" % resp.status})
                _text = await resp.text()
        _m = _re.search(r'const FK_VERSION = "([^"]+)"', _text)
        remote = _m.group(1) if _m else ""
        has = bool(remote) and _fk_ver_key(remote) > _fk_ver_key(local)
        return web.json_response({"ok": True, "local": local, "remote": remote, "has_update": has, "repo": FK_REPO_URL})
    except Exception as e:
        print("[FluxKlein] check_update error: %s" % e)
        return web.json_response({"ok": False, "error": str(e)})

@PromptServer.instance.routes.get("/flux_klein/config")
async def get_config(request):
    cfg = _load_config()
    return web.json_response({
        "dummy": cfg.get("dummy", ""),
        "lora_triggers_custom": cfg.get("lora_triggers_custom", {}),
        "t2i_templates": cfg.get("t2i_templates", []),
        "discover_prompts": cfg.get("discover_prompts", {}),
        "autofill_prompts": cfg.get("autofill_prompts", {}),
    })


@PromptServer.instance.routes.post("/flux_klein/config")
async def save_config_route(request):
    try:
        patch = await request.json()
        if not isinstance(patch, dict):
            return web.json_response({"ok": False, "error": "invalid payload"}, status=400)
        _save_config(patch)
        return web.json_response({"ok": True})
    except Exception as e:
        print(f"[FluxKlein] config save error: {e}")
        return web.json_response({"ok": False, "error": str(e)}, status=500)


@PromptServer.instance.routes.get("/flux_klein/gallery")
async def get_gallery(request):
    output_dir = _get_output_dir()
    try:
        offset = max(0, int(request.query.get("offset", 0)))
    except Exception:
        offset = 0
    try:
        limit = min(max(1, int(request.query.get("limit", 20))), 200)
    except Exception:
        limit = 20
    subf = request.query.get("subfolder", "")
    favonly = request.query.get("favonly", "0") == "1"
    try:
        search = _safe_resolve_output_path(output_dir, subf) if subf else output_dir
    except ValueError:
        return web.json_response({"images": [], "total": 0, "offset": offset, "limit": limit, "error": "invalid subfolder"}, status=400)

    assets_dir = os.path.normpath(_safe_resolve_output_path(output_dir, os.path.join(SUBFOLDER, "assets")))

    if favonly:
        # Fast path: read favorites index, resolve to existing files sorted by mtime
        fav_names = _load_favorites()
        subf_dir = os.path.normpath(_safe_resolve_output_path(output_dir, SUBFOLDER))
        unique = []
        missing = set()
        for name in fav_names:
            p = os.path.join(subf_dir, name)
            if os.path.isfile(p):
                unique.append(p)
            else:
                missing.add(name)
        if missing:
            _save_favorites(fav_names - missing)
        unique.sort(key=os.path.getmtime, reverse=True)
    else:
        search_norm = os.path.normpath(search)
        exclude_assets = not search_norm.startswith(assets_dir + os.sep) and search_norm != assets_dir
        unique = []
        if os.path.isdir(search):
            pngs = glob.glob(os.path.join(search, "**", "*.png"), recursive=True)
            filtered = [p for p in pngs if not exclude_assets or not os.path.normpath(p).startswith(assets_dir + os.sep)]
            unique = sorted(set(filtered), key=os.path.getmtime, reverse=True)

    fav_set = _load_favorites() if not favonly else fav_names
    images = []
    for f in unique[offset:offset + limit]:
        rel = os.path.relpath(os.path.dirname(f), output_dir)
        fname = os.path.basename(f)
        images.append({
            "filename": fname,
            "subfolder": "" if rel == "." else rel,
            "mtime": os.path.getmtime(f),
            "key": _file_key(fname, "" if rel == "." else rel),
            "has_meta": os.path.exists(_meta_path(f)) or os.path.exists(_meta_path_legacy(f)),
            "favorite": fname in fav_set,
        })
    return web.json_response({"images": images, "total": len(unique), "offset": offset, "limit": limit})


@PromptServer.instance.routes.post("/flux_klein/save_meta")
async def save_meta(request):
    try:
        data = await request.json()
        filename = data.get("filename", "")
        subfolder = data.get("subfolder", "")
        meta = data.get("meta", {})
        if not filename:
            return web.json_response({"ok": False, "error": "no filename"})
        output_dir = _get_output_dir()
        try:
            vpath = _safe_resolve_output_path(output_dir, subfolder, filename)
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid path"}, status=400)
        if not os.path.exists(vpath):
            return web.json_response({"ok": False, "error": f"not found: {vpath}"})
        ok = _write_json_meta(vpath, meta)
        return web.json_response({"ok": ok, "filename": filename})
    except Exception as e:
        print(f"[FluxKlein] save_meta error: {e}")
        return web.json_response({"ok": False, "error": str(e)})


@PromptServer.instance.routes.post("/flux_klein/save_temp")
async def save_temp(request):
    """Move a temp (PreviewImage) result into the gallery output folder and write
    its metadata. Used when auto-save is off and the user clicks Save on a result."""
    try:
        data = await request.json()
        temp_filename = data.get("filename", "")
        temp_subfolder = data.get("subfolder", "")
        meta = data.get("meta", {})
        if not temp_filename:
            return web.json_response({"ok": False, "error": "no filename"})

        # Resolve the source temp file safely inside the temp directory.
        temp_base = Path(folder_paths.get_temp_directory()).resolve()
        src = (temp_base / temp_subfolder / temp_filename).resolve()
        try:
            src.relative_to(temp_base)
        except Exception:
            return web.json_response({"ok": False, "error": "invalid temp path"}, status=400)
        if not src.exists():
            return web.json_response({"ok": False, "error": f"temp not found: {temp_filename}"})

        # Destination: output/one-node-flux-2-klein/<unique f2k name>.png
        output_dir = _get_output_dir()
        dest_dir = os.path.join(output_dir, SUBFOLDER)
        os.makedirs(dest_dir, exist_ok=True)
        # Build a unique f2k_NNNNN_.png name so it matches the SaveImage convention.
        idx = 1
        existing = glob.glob(os.path.join(dest_dir, "f2k_*_.png"))
        for f in existing:
            m = os.path.basename(f)
            try:
                n = int(m.split("_")[1])
                if n >= idx:
                    idx = n + 1
            except Exception:
                pass
        dest_name = f"f2k_{idx:05d}_.png"
        dest_path = os.path.join(dest_dir, dest_name)
        while os.path.exists(dest_path):
            idx += 1
            dest_name = f"f2k_{idx:05d}_.png"
            dest_path = os.path.join(dest_dir, dest_name)

        shutil.copy2(str(src), dest_path)
        if meta:
            _write_json_meta(dest_path, meta)
        return web.json_response({"ok": True, "filename": dest_name, "subfolder": SUBFOLDER})
    except Exception as e:
        print(f"[FluxKlein] save_temp error: {e}")
        return web.json_response({"ok": False, "error": str(e)})


@PromptServer.instance.routes.post("/flux_klein/stage_input")
async def stage_input(request):
    """Copy an existing result (output or temp) into the ComfyUI input folder so a
    workflow's LoadImage can read it. Used by quick-upscale, which re-feeds the image
    currently shown in the preview back into the upscale workflow.
    Returns the input-folder filename to put into LoadImage."""
    try:
        data = await request.json()
        filename = data.get("filename", "")
        subfolder = data.get("subfolder", "") or ""
        ftype = data.get("type", "output") or "output"
        if not filename:
            return web.json_response({"ok": False, "error": "no filename"}, status=400)

        src = _resolve_image_file(filename, subfolder, ftype)
        if not src:
            return web.json_response({"ok": False, "error": f"not found: {filename}"}, status=404)

        input_dir = Path(folder_paths.get_input_directory()).resolve()
        os.makedirs(str(input_dir), exist_ok=True)
        ext = os.path.splitext(filename)[1] or ".png"
        dest_name = f"fk_upscale_src_{uuid.uuid4().hex[:10]}{ext}"
        dest_path = input_dir / dest_name
        shutil.copy2(str(src), str(dest_path))
        return web.json_response({"ok": True, "name": dest_name})
    except Exception as e:
        print(f"[FluxKlein] stage_input error: {e}")
        return web.json_response({"ok": False, "error": str(e)}, status=500)


@PromptServer.instance.routes.post("/flux_klein/update_meta")
async def update_meta(request):
    try:
        data = await request.json()
        filename = data.get("filename", "")
        subfolder = data.get("subfolder", "")
        patch = data.get("patch", {})
        if not filename or not isinstance(patch, dict):
            return web.json_response({"ok": False, "error": "bad request"})
        output_dir = _get_output_dir()
        try:
            vpath = _safe_resolve_output_path(output_dir, subfolder, filename)
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid path"}, status=400)
        existing = _read_json_meta(vpath) or {}
        existing.update(patch)
        ok = _write_json_meta(vpath, existing)
        if "favorite" in patch:
            if patch["favorite"] is True:
                _favorites_add(filename)
            else:
                _favorites_remove(filename)
        return web.json_response({"ok": ok})
    except Exception as e:
        print(f"[FluxKlein] update_meta error: {e}")
        return web.json_response({"ok": False, "error": str(e)})


@PromptServer.instance.routes.get("/flux_klein/meta")
async def get_meta(request):
    filename = request.query.get("filename", "")
    subfolder = request.query.get("subfolder", "")
    if not filename:
        return web.json_response({"ok": False, "error": "no filename"})
    output_dir = _get_output_dir()
    try:
        vpath = _safe_resolve_output_path(output_dir, subfolder, filename)
    except ValueError:
        return web.json_response({"ok": False, "error": "invalid path"}, status=400)
    if not os.path.exists(vpath):
        return web.json_response({"ok": False, "error": "image not found"})
    meta = _read_json_meta(vpath)
    if meta is None:
        return web.json_response({"ok": False, "error": "no metadata"})
    return web.json_response({"ok": True, "meta": meta})


@PromptServer.instance.routes.post("/flux_klein/open_folder")
async def open_folder(request):
    try:
        data = await request.json()
        filename = data.get("filename", "")
        subfolder = data.get("subfolder", "")
        if not filename:
            return web.json_response({"ok": False, "error": "no filename"})
        output_dir = _get_output_dir()
        try:
            vpath = _safe_resolve_output_path(output_dir, subfolder, filename)
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid path"}, status=400)
        if not os.path.exists(vpath):
            return web.json_response({"ok": False, "error": "file not found"})
        import platform
        import subprocess as _sp
        system = platform.system()
        if system == "Windows":
            _sp.Popen(["explorer", "/select,", vpath.replace("/", "\\")])
        elif system == "Darwin":
            _sp.Popen(["open", "-R", vpath])
        else:
            _sp.Popen(["xdg-open", os.path.dirname(vpath)])
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)})


@PromptServer.instance.routes.post("/flux_klein/delete")
async def delete_image(request):
    try:
        data = await request.json()
        filename = data.get("filename", "")
        subfolder = data.get("subfolder", "")
        if not filename:
            return web.json_response({"ok": False, "error": "filename required"}, status=400)
        output_dir = _get_output_dir()
        try:
            img_path = _safe_resolve_output_path(output_dir, subfolder, filename)
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid path"}, status=400)
        if not os.path.exists(img_path):
            return web.json_response({"ok": False, "error": "file not found"}, status=404)
        os.remove(img_path)
        for json_path in (_meta_path(img_path), _meta_path_legacy(img_path)):
            if os.path.exists(json_path):
                try:
                    os.remove(json_path)
                except Exception:
                    pass
        _favorites_remove(filename)
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)})


def _scan(folder_key, extensions=None):
    exts = extensions or [".safetensors", ".ckpt", ".pt", ".pth"]
    try:
        bases = folder_paths.get_folder_paths(folder_key)
    except Exception:
        return ["none"]
    found = []
    for base in bases:
        if not os.path.isdir(base):
            continue
        # followlinks=True so symlinked LoRA folders (e.g. on another drive) are scanned
        for root, _, files in os.walk(base, followlinks=True):
            for fn in files:
                if any(fn.lower().endswith(e) for e in exts):
                    found.append(os.path.relpath(os.path.join(root, fn), base))
    return sorted(found) if found else ["none"]


def _scan_path(path, extensions=None):
    exts = extensions or [".safetensors", ".ckpt", ".pt", ".pth"]
    if not os.path.isdir(path):
        return ["none"]
    found = []
    # followlinks=True so symlinked folders (e.g. on another drive) are scanned
    for root, _, files in os.walk(path, followlinks=True):
        for fn in files:
            if any(fn.lower().endswith(e) for e in exts):
                found.append(os.path.relpath(os.path.join(root, fn), path))
    return sorted(found) if found else ["none"]


@PromptServer.instance.routes.get("/flux_klein/models")
async def get_models(request):
    # Diffusion models (unet) â€” flux-2-klein variants
    try:
        diff = _scan("diffusion_models")
    except Exception:
        try:
            import folder_paths as fp
            diff = _scan_path(os.path.join(os.path.dirname(getattr(fp, "models_dir", "")), "models", "diffusion_models"))
        except Exception:
            diff = ["none"]

    # Text encoders
    try:
        te = _scan("text_encoders")
    except Exception:
        te = ["none"]

    # VAEs
    try:
        vaes = _scan("vae")
    except Exception:
        vaes = ["none"]

    # LoRAs
    try:
        loras = _scan("loras")
    except Exception:
        loras = ["none"]

    return web.json_response({
        "diffusion_models": diff,
        "text_encoders": te,
        "vaes": vaes,
        "loras": loras,
    })


def _read_safetensors_header(path):
    """Read only the JSON header from a .safetensors file (no weight loading)."""
    try:
        with open(path, "rb") as f:
            length_bytes = f.read(8)
            if len(length_bytes) < 8:
                return None
            import struct
            header_len = struct.unpack("<Q", length_bytes)[0]
            if header_len > 100 * 1024 * 1024:  # sanity: skip if >100MB header
                return None
            header_bytes = f.read(header_len)
        return json.loads(header_bytes.decode("utf-8"))
    except Exception:
        return None


def _extract_trigger_words(header):
    """Extract trigger words from safetensors metadata dict."""
    if not header:
        return []
    meta = header.get("__metadata__", {})
    if not isinstance(meta, dict):
        return []

    triggers = []

    # 1. modelspec.trigger_phrase (single string)
    v = meta.get("modelspec.trigger_phrase") or meta.get("trigger_phrase") or meta.get("trigger_word")
    if v and isinstance(v, str) and v.strip():
        triggers.extend([t.strip() for t in v.split(",") if t.strip()])

    # 2. ss_trigger_words (JSON array or plain string)
    raw = meta.get("ss_trigger_words")
    if raw:
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    triggers.extend([str(t).strip() for t in parsed if str(t).strip()])
                elif isinstance(parsed, str) and parsed.strip():
                    triggers.extend([t.strip() for t in parsed.split(",") if t.strip()])
            except Exception:
                triggers.extend([t.strip() for t in raw.split(",") if t.strip()])
        elif isinstance(raw, list):
            triggers.extend([str(t).strip() for t in raw if str(t).strip()])

    # 3. ss_tag_frequency â€” pick top-level keys that look like trigger words
    #    (skip generic tags like quality/style boilerplates)
    tag_freq_raw = meta.get("ss_tag_frequency")
    if tag_freq_raw and not triggers:
        try:
            tag_freq = json.loads(tag_freq_raw) if isinstance(tag_freq_raw, str) else tag_freq_raw
            if isinstance(tag_freq, dict):
                # tag_freq is {dataset_name: {tag: count, ...}, ...}
                all_tags = {}
                for ds_tags in tag_freq.values():
                    if isinstance(ds_tags, dict):
                        for tag, count in ds_tags.items():
                            all_tags[tag] = all_tags.get(tag, 0) + (count if isinstance(count, int) else 0)
                if all_tags:
                    # Return the top 5 most frequent tags as hints
                    top = sorted(all_tags.items(), key=lambda x: x[1], reverse=True)[:5]
                    triggers.extend([t for t, _ in top])
        except Exception:
            pass

    # Deduplicate preserving order
    seen = set()
    result = []
    for t in triggers:
        if t.lower() not in seen:
            seen.add(t.lower())
            result.append(t)
    return result


@PromptServer.instance.routes.get("/flux_klein/lora_triggers")
async def lora_triggers(request):
    lora_name = request.query.get("name", "")
    if not lora_name:
        return web.json_response({"ok": False, "error": "no name"}, status=400)
    try:
        bases = folder_paths.get_folder_paths("loras")
    except Exception:
        return web.json_response({"ok": False, "error": "cannot resolve loras folder"}, status=500)
    for base in bases:
        candidate = os.path.normpath(os.path.join(base, lora_name))
        # Path traversal guard
        try:
            Path(candidate).resolve().relative_to(Path(base).resolve())
        except Exception:
            continue
        if os.path.isfile(candidate) and candidate.lower().endswith(".safetensors"):
            header = _read_safetensors_header(candidate)
            triggers = _extract_trigger_words(header)
            return web.json_response({"ok": True, "triggers": triggers, "name": lora_name})
    return web.json_response({"ok": False, "error": "file not found", "triggers": []})


# Stores the currently-shown output image per node instance (keyed by the node's
# graph id). JS posts here after every generation and whenever the user clicks
# through a batch, so noop() can hand the visible image to downstream nodes on the
# next graph run. Value: {"filename","subfolder","type"} or None.
_last_output_by_node = {}


def _resolve_image_file(filename, subfolder="", ftype="output"):
    """Safely resolve a generated image to an absolute path. Handles the output
    folder and ComfyUI's temp folder (used for unsaved auto-save-off results)."""
    if not filename:
        return None
    if ftype == "temp":
        base = Path(folder_paths.get_temp_directory()).resolve()
    elif ftype == "input":
        base = Path(folder_paths.get_input_directory()).resolve()
    else:
        base = Path(_get_output_dir()).resolve()
    target = base
    if subfolder:
        target = target / subfolder
    target = (target / filename).resolve()
    try:
        target.relative_to(base)  # path-traversal guard
    except Exception:
        return None
    return str(target) if os.path.isfile(target) else None


@PromptServer.instance.routes.post("/flux_klein/set_output")
async def set_output(request):
    try:
        data = await request.json()
        node_id = str(data.get("node_id", ""))
        if not node_id:
            return web.json_response({"ok": False, "error": "no node_id"}, status=400)
        fn = data.get("filename")
        if fn:
            _last_output_by_node[node_id] = {
                "filename": fn,
                "subfolder": data.get("subfolder", "") or "",
                "type": data.get("type", "output") or "output",
            }
        else:
            _last_output_by_node.pop(node_id, None)
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=500)


def _empty_image_tensor():
    import torch
    return torch.zeros((1, 64, 64, 3), dtype=torch.float32)


def _load_image_tensor(info):
    """Load a stored output image into a ComfyUI IMAGE tensor [1,H,W,3] float32."""
    try:
        import torch
        import numpy as np
        from PIL import Image, ImageOps
    except Exception:
        return _empty_image_tensor()
    if not info:
        return _empty_image_tensor()
    path = _resolve_image_file(info.get("filename", ""), info.get("subfolder", ""), info.get("type", "output"))
    if not path:
        return _empty_image_tensor()
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGB")
        arr = np.array(img).astype(np.float32) / 255.0
        return torch.from_numpy(arr)[None, ]
    except Exception:
        return _empty_image_tensor()


class FluxKleinOneNode:
    @classmethod
    def INPUT_TYPES(cls):
        # `prompt` is an optional STRING input; when connected, JS reads its value at
        # generate time and uses it in place of the prompt box (per mode).
        return {
            "required": {},
            "optional": {"prompt": ("STRING", {"forceInput": True})},
            "hidden": {"unique_id": "UNIQUE_ID"},
        }
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "noop"
    CATEGORY = "One Node"
    OUTPUT_NODE = True

    def noop(self, unique_id=None, **kwargs):
        # Return the image currently shown in this node's preview (set by JS via
        # POST /flux_klein/set_output after each generation / batch step).
        info = _last_output_by_node.get(str(unique_id))
        return {"result": (_load_image_tensor(info),)}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")


NODE_CLASS_MAPPINGS = {"FluxKleinOneNode": FluxKleinOneNode}
NODE_DISPLAY_NAME_MAPPINGS = {"FluxKleinOneNode": "One Node · FLUX.2 [klein]"}

_migrate_meta_sidecars()

# ── Prompt translation (zh ⇄ en) for prompt boxes ──────────────────────────
# POST {"text": "...", "to": "en"|"zh"} → {"translated": "..."} | {"unchanged": true} | error
# Providers: local Ollama model → Google gtx → MyMemory (Baidu removed).
import re as _re
import os as _os
import time as _time
import hashlib as _hashlib
import asyncio as _asyncio
import urllib.parse as _uparse

_CJK_RE = _re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uff01-\uff5e]')
_ASCII_WORD_RE = _re.compile(r'[A-Za-z]{2}')

def _tr_chunks(text, limit=400):
    # Split into units: newlines / sentence enders kept with their text.
    units = []
    for para in _re.split(r'(\n+)', text):
        if not para:
            continue
        if para.startswith('\n'):
            units.append(para)
            continue
        buf = ''
        for sent in _re.split(r'([。！？!?；;]+)', para):
            buf += sent
            if _re.search(r'[。！？!?；;]$', buf) or len(buf) > limit:
                while len(buf) > limit:
                    units.append(buf[:limit]); buf = buf[limit:]
                if buf:
                    units.append(buf); buf = ''
        if buf:
            units.append(buf)
    # Pack units greedily under limit.
    chunks, cur = [], ''
    for u in units:
        if cur and len(cur) + len(u) > limit:
            chunks.append(cur); cur = u
        else:
            cur += u
    if cur:
        chunks.append(cur)
    return chunks

async def _tr_http_get(url, timeout):
    import aiohttp
    async with aiohttp.ClientSession() as sess:
        async with sess.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            return await resp.text()

async def _tr_google(chunk, to):
    url = ('https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl='
           + to + '&dt=t&q=' + _uparse.quote(chunk))
    data = json.loads(await _tr_http_get(url, 8))
    return ''.join(seg[0] for seg in data[0] if seg and seg[0])

async def _tr_mymemory(chunk, to):
    pair = 'zh-CN|en' if to == 'en' else 'en|zh-CN'
    url = ('https://api.mymemory.translated.net/get?langpair=' + pair + '&q='
           + _uparse.quote(chunk))
    data = json.loads(await _tr_http_get(url, 15))
    out = (data.get('responseData') or {}).get('translatedText') or ''
    if not out or 'MYMEMORY WARNING' in out or 'INVALID' in out.upper():
        raise RuntimeError('mymemory quota exhausted / invalid response')
    return out

def _tr_resolve_to(text, to):
    # 'auto': Chinese present → en; else English words present → zh; else None (skip).
    if to != 'auto':
        return to
    if _CJK_RE.search(text):
        return 'en'
    if _ASCII_WORD_RE.search(text):
        return 'zh'
    return None

async def _tr_ollama(chunk, to):
    # Local Ollama vision/text model as the primary translation engine: offline,
    # no API key, works on any machine once the model is bundled. Falls through
    # to the online providers if Ollama is not running.
    import aiohttp
    lang = "English" if to == "en" else "Simplified Chinese"
    sys_prompt = ("You are a precise translator. Translate the user text into %s. "
                  "Preserve line breaks and meaning. Output ONLY the translated text, "
                  "no explanations, no quotes. /no_think" % lang)
    payload = {
        "model": _CHAT_DEFAULT_MODEL,
        "messages": [{"role": "system", "content": sys_prompt},
                     {"role": "user", "content": chunk}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_predict": 4096},
    }
    async with aiohttp.ClientSession() as sess:
        async with sess.post(_OLLAMA_BASE + "/api/chat", json=payload,
                             timeout=aiohttp.ClientTimeout(total=60)) as resp:
            if resp.status != 200:
                raise RuntimeError("ollama translate %s" % resp.status)
            data = await resp.json()
    out = ((data.get("message") or {}).get("content") or "").strip()
    if not out:
        raise RuntimeError("ollama translate empty")
    return out


# ---- Hy-MT3-1.8B local GGUF translator (llama.cpp): primary offline engine ----
import threading as _threading

_HYMT3_PATH = os.environ.get(
    "FLUX_KLEIN_MT_MODEL",
    os.path.join(folder_paths.models_dir, "LLM", "Hy-MT3-1.8B-Q4_K_M.gguf"))
_HYMT3_LOCK = _threading.Lock()
_HYMT3_LLM = None
_HYMT3_LAST_USED = 0.0
_HYMT3_KEEP_ALIVE = float(os.environ.get("FLUX_KLEIN_MT_KEEP_ALIVE", "300"))
_HYMT3_REAPER = None


def _hymt3_unload():
    global _HYMT3_LLM
    with _HYMT3_LOCK:
        llm = _HYMT3_LLM
        _HYMT3_LLM = None
    if llm is not None:
        try:
            del llm
        except Exception:
            pass
        try:
            import gc
            gc.collect()
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        print("[FluxKlein] Hy-MT3 unloaded (VRAM released)")
    return True


def _hymt3_reaper():
    # Polls only while the model is resident. On release (idle timeout or a
    # manual VRAM purge) it exits and clears its own handle, so it is not a
    # perpetual background poller.
    global _HYMT3_REAPER
    me = _threading.current_thread()
    while True:
        _threading.Event().wait(30)
        with _HYMT3_LOCK:
            if _HYMT3_LLM is None:
                idle = True
            else:
                idle = (_time.time() - _HYMT3_LAST_USED) > _HYMT3_KEEP_ALIVE
        if idle:
            _hymt3_unload()
            with _HYMT3_LOCK:
                if _HYMT3_REAPER is me:
                    _HYMT3_REAPER = None
            return

def _hymt3_prompt(chunk, to):
    # Hy-MT3 default translation prompt (full language name, no system prompt).
    if to == "en":
        return ("Translate the following text into English. Note that you should "
                "only output the translated result without any additional explanation:\n\n" + chunk)
    return ("将以下文本翻译为 简体中文，注意只需要输出翻译后的结果，不要额外解释：\n\n" + chunk)


def _hymt3_get_llm():
    global _HYMT3_LLM, _HYMT3_LAST_USED, _HYMT3_REAPER
    with _HYMT3_LOCK:
        if _HYMT3_LLM is None:
            from llama_cpp import Llama
            _HYMT3_LLM = Llama(model_path=_HYMT3_PATH, n_ctx=8192,
                               n_gpu_layers=-1, verbose=False)
        _HYMT3_LAST_USED = _time.time()
        if _HYMT3_REAPER is None:
            _HYMT3_REAPER = _threading.Thread(target=_hymt3_reaper, daemon=True)
            _HYMT3_REAPER.start()
    return _HYMT3_LLM


def _hymt3_translate_sync(chunk, to):
    llm = _hymt3_get_llm()
    prompt = _hymt3_prompt(chunk, to)
    params = {"temperature": 0.7, "top_p": 0.6, "top_k": 20,
              "repeat_penalty": 1.05, "max_tokens": 4096}
    try:
        out = llm.create_chat_completion(
            messages=[{"role": "user", "content": prompt}], **params)
        text = out["choices"][0]["message"]["content"]
    except Exception:
        res = llm(prompt, **params)
        text = res["choices"][0]["text"]
    return (text or "").strip()


async def _tr_hymt3(chunk, to):
    global _HYMT3_LAST_USED
    if not os.path.isfile(_HYMT3_PATH):
        raise RuntimeError("hymt3 model not found")
    loop = _asyncio.get_running_loop()
    out = await loop.run_in_executor(None, _hymt3_translate_sync, chunk, to)
    if not out:
        raise RuntimeError("hymt3 empty")
    _HYMT3_LAST_USED = _time.time()
    return out

async def _translate_text(text, to):
    chunks = _tr_chunks(text)
    outs = []
    for ch in chunks:
        piece = None
        # 在线引擎优先(快)，本地 thinking 模型兜底(离线可用)
        for provider in (_tr_hymt3, _tr_mymemory, _tr_google, _tr_ollama):
            try:
                piece = await provider(ch, to)
                break
            except Exception:
                continue
        if piece is None:
            raise RuntimeError('all translation providers failed')
        if outs and not outs[-1].endswith('\n') and not ch.startswith('\n'):
            outs.append(' ')
        outs.append(piece)
    return ''.join(outs)

async def _translate_route(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({'error': 'invalid JSON body'}, status=400)
    body = body or {}
    text = str(body.get('text', ''))
    to = body.get('to', 'auto')
    if to not in ('auto', 'en', 'zh'):
        to = 'auto'
    if not text.strip():
        return web.json_response({'translated': '', 'unchanged': True})
    resolved = _tr_resolve_to(text, to)
    if resolved is None:
        return web.json_response({'translated': text, 'unchanged': True})
    try:
        translated = await _translate_text(text, resolved)
        return web.json_response({'translated': translated})
    except Exception as e:
        return web.json_response({'error': 'translation failed: %s' % e}, status=502)

PromptServer.instance.routes.post("/flux_klein/translate")(_translate_route)

# ---- Ollama reverse-prompt route (replaces the llama.cpp GGUF VLM in depth mode) ----
import re as _fk_re
import base64 as _fk_b64

_DEPTH_INSTR = {
    "Normal - Describe": "请用中文客观描述这张图片的主体、场景、构图、光影与氛围，作为AI出图提示词，控制在200字以内，不要总结。",
    "Prompt Style - Tags": "请用中文以逗号分隔的关键词形式描述这张图片的主体、服装、动作、场景、构图、光影、氛围，作为AI出图提示词，控制在200字以内，不要总结。",
    "Prompt Style - Simple": "请用中文简洁描述这张图片的主要内容与氛围，作为AI出图提示词，控制在80字以内，不要总结。",
    "Prompt Style - Detailed": "请用中文详细描述这张图片的主体、服装、动作、前景、背景、构图、光影与氛围，作为AI出图提示词，控制在300字以内，不要总结。",
    "Prompt Style - Extreme Detailed": "你是一位专业的AI图像生成提示词工程师。请详细描述这张图像主体、服装、动作、前景、中景、背景、构图、视觉引导、光影氛围等细节并创作出具有深度、氛围和艺术感的中文图像提示词。要求：中文提示词，不出现对水印的描述，不出现无关的文字符号，不需要总结，限制在800字以内。",
    "Prompt Style - Cinematic": "请用中文以电影感的语言描述这张图片的镜头、构图、光影、色调与氛围，作为AI出图提示词，控制在300字以内，不要总结。",
    "Creative - Detailed Analysis": "请用中文创作一段富有细节与画面感的AI出图提示词，融合图片中的主体、场景、构图、色彩、光影与情绪等元素，控制在400字以内，不要总结。",
    "Creative - Short Story": "请用中文根据这张图片创作一段简短的画面描述（像一个小故事的开场），作为AI出图提示词，控制在200字以内，不要总结。",
    "Creative - Refine & Expand Prompt": "请用中文观察这张图片，创作一段精炼且富有画面感的AI出图提示词，适当扩展细节，控制在300字以内，不要总结。",
}
_DEPTH_DEFAULT_INSTR = "请用中文详细描述这张图片的主体、服装、动作、构图、光影与氛围，作为AI出图提示词，控制在200字以内，不要总结。"


_FK_STRICT_WRAP = "请直接输出这段图片的AI出图提示词正文，不要任何分析过程、不要分点、不要标签、不要前言后缀，只输出提示词本身。"


def _fk_strict_instr(instr):
    # 思考型 VLM 即使 think=false 也会输出分析结构；加统一强指令前缀，要求只输出提示词本体。
    return _FK_STRICT_WRAP + (instr or "")



def _fk_extract_caption(msg):
    # qwen3-vl:8b-thinking 把最终答案放在 content，缺 content 时回退到 thinking。
    content = (msg.get("content") or "").strip()
    tk = msg.get("thinking") or ""
    tk = _fk_re.sub(r"</?think>", "", tk).strip()
    raw = content or tk
    try:
        from .fk_caption_clean import _fk_clean_caption
    except Exception:
        _fk_clean_caption = None
    if _fk_clean_caption is None:
        return raw.strip()
    result = _fk_clean_caption(raw)
    try:
        from .fk_caption_clean import _fk_strip_analysis
        result = _fk_strip_analysis(result)
    except Exception:
        pass
    return result

async def _fk_reverse_cloud(b64, instr, temp, mt):
    """云端反推提示词（OpenAI 兼容 /chat/completions）。失败返回 (None, "")。"""
    import aiohttp
    cfg = _load_config()
    base = (cfg.get("chat_cloud_base_url") or "").strip().rstrip("/")
    key = (cfg.get("chat_cloud_api_key") or "").strip()
    model = (cfg.get("chat_cloud_model") or "").strip()
    if not base or not key or not model:
        return None, ""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": instr},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
        ]}],
        "stream": False,
        "max_tokens": max(512, int(mt) * 3),
        "temperature": float(temp),
    }
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    try:
        async with aiohttp.ClientSession(trust_env=False) as sess:
            async with sess.post(base + "/chat/completions", json=payload, headers=headers,
                                 timeout=aiohttp.ClientTimeout(total=180)) as resp:
                if resp.status != 200:
                    return None, ""
                data = await resp.json()
        ch = data.get("choices") or [{}]
        msg = ch[0].get("message") or {}
        content = (msg.get("content") or "").strip()
        if not content:
            return None, ""
        return _fk_extract_caption({"content": content}), model
    except Exception:
        return None, ""

async def _reverse_prompt_route(request):
    import aiohttp
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid JSON body"}, status=400)
    body = body or {}
    filename = (body.get("image") or "").strip()
    if not filename:
        return web.json_response({"error": "no image"}, status=400)
    src = _resolve_image_file(filename, "", "input") or _resolve_image_file(filename, "", "output")
    if not src:
        return web.json_response({"error": "image not found: %s" % filename}, status=404)
    try:
        raw = _fk_io.open(src, "rb").read()
    except Exception as e:
        return web.json_response({"error": "read failed: %s" % e}, status=500)
    b64 = _fk_b64.b64encode(raw).decode("ascii")
    preset = (body.get("preset") or "").strip()
    instr = _fk_strict_instr(_DEPTH_INSTR.get(preset) or _DEPTH_DEFAULT_INSTR)
    model = (body.get("model") or _CHAT_DEFAULT_MODEL).strip()
    think = bool(body.get("think", False))
    try:
        mt = int(body.get("max_tokens") or 256)
    except Exception:
        mt = 256
    try:
        temp = float(body.get("temperature"))
    except Exception:
        temp = 0.8
    # 跟随 AI 助手模型选择：backend=cloud 时走云端 OpenAI 兼容接口，失败回退本地
    if (body.get("backend") or "").strip() == "cloud":
        _cap, _cmodel = await _fk_reverse_cloud(b64, instr, temp, mt)
        if _cap is not None:
            return web.json_response({"caption": _cap, "model": _cmodel, "backend": "cloud"})
    num_predict = max(1200, mt * 3)
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": instr, "images": [b64]}],
        "stream": False,
        "think": think,
        "options": {"temperature": temp, "num_predict": num_predict, "num_ctx": 8192},
        "keep_alive": os.environ.get("FLUX_KLEIN_KEEP_ALIVE", "5m"),
    }
    try:
        async with aiohttp.ClientSession(trust_env=False) as sess:
            async with sess.post(_OLLAMA_BASE + "/api/chat", json=payload,
                                 timeout=aiohttp.ClientTimeout(total=180)) as resp:
                if resp.status != 200:
                    txt = await resp.text()
                    return web.json_response({"error": "ollama %s: %s" % (resp.status, txt[:300])}, status=502)
                data = await resp.json()
        msg = data.get("message") or {}
        caption = _fk_extract_caption(msg)
        return web.json_response({"caption": caption, "model": model})
    except aiohttp.ClientError as e:
        return web.json_response({"error": "ollama unreachable: %s" % e, "offline": True}, status=503)
    except Exception as e:
        return web.json_response({"error": "%s: %s" % (type(e).__name__, e)}, status=500)


PromptServer.instance.routes.post("/flux_klein/reverse_prompt")(_reverse_prompt_route)



# ?? High-fidelity cutout node (FluxKleinCutout) ??????????????????????????????
# Wraps rembg directly so the cutout module can offer BiRefNet (the open-source
# matting quality ceiling) plus optional alpha-matting edge refinement, which the
# stock essentials RemBGSession+ node cannot expose. Returns RGBA (transparent) as
# IMAGE and the foreground alpha as MASK. Sessions are cached per model name.
_FK_RMBG_SESS = {}
def _fk_rmbg_session():
    # 懒加载并缓存 RMBG-1.4 onnx 会话；优先 CUDA，缺依赖自动回退 CPU
    if _FK_RMBG_SESS.get("sess") is not None:
        return _FK_RMBG_SESS["sess"]
    import onnxruntime as ort
    mp = os.path.join(folder_paths.models_dir, "rmbg", "RMBG-1.4.onnx")
    if not os.path.exists(mp):
        raise RuntimeError("RMBG 模型缺失：models/rmbg/RMBG-1.4.onnx")
    prov = ["CPUExecutionProvider"]
    try:
        if "CUDAExecutionProvider" in ort.get_available_providers():
            prov = ["CUDAExecutionProvider","CPUExecutionProvider"]
    except Exception:
        pass
    sess = ort.InferenceSession(mp, providers=prov)
    _FK_RMBG_SESS["sess"] = sess
    return sess

def _fk_rmbg_alpha(arr):
    # arr: float32 HxWx3 in 0..255 -> 返回 0..1 的 alpha (HxW)
    import numpy as np, cv2
    sess = _fk_rmbg_session()
    h, w = arr.shape[:2]
    img = (arr.astype(np.float32)/255.0)
    img = cv2.resize(img, (1024,1024), interpolation=cv2.INTER_LINEAR)
    img = (img - 0.5) / 0.5
    img = img.transpose(2,0,1)[None,:,:,:].astype(np.float32)
    out = sess.run(None, {sess.get_inputs()[0].name: img})[0]
    a = out[0,0]
    a = np.clip(a, 0.0, 1.0).astype(np.float32)
    a = cv2.resize(a, (w,h), interpolation=cv2.INTER_LINEAR)
    return a

def _fk_refine_alpha(image01, alpha, r=90, eps=1e-3):
    # 引导滤波 alpha matting：用原图结构精修粗蒙版边缘（恢复篮网/发丝等细结构）
    # image01: float32 HxWx3 (0..1) 原图；alpha: float32 HxW (0..1) 粗蒙版
    import numpy as np, cv2
    try:
        img_u8 = (np.clip(image01, 0, 1) * 255.0).astype(np.uint8)
        guide = cv2.cvtColor(img_u8, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
        m = np.clip(alpha, 0, 1).astype(np.float32)
        refined = cv2.ximgproc.guidedFilter(guide, m, r, eps)
        return np.clip(refined, 0.0, 1.0).astype(np.float32)
    except Exception:
        return alpha

def _fk_fill_holes(mask):
    import numpy as np, cv2
    m = mask.astype(np.uint8)
    cnts, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    filled = m.copy()
    if hier is not None:
        for i in range(len(cnts)):
            if hier[0][i][3] != -1:
                cv2.drawContours(filled, [cnts[i]], -1, 1, -1)
    return filled.astype(bool)

class FluxKleinWhiteCutout:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "bg_color": ("STRING", {"default": "#ffffff"}),
                "edge_shrink": ("INT", {"default": 1, "min": 0, "max": 20}),
                "edge_feather": ("INT", {"default": 1, "min": 0, "max": 20}),
                "fill_holes": ("BOOLEAN", {"default": True}),
                "bg_mode": (["transparent", "solid color"], {"default": "transparent"}),
                "keep_bg": ("BOOLEAN", {"default": False}),
            },
            "optional": {
                "keep_mask": ("MASK",),
            },
        }

    RETURN_TYPES = ("IMAGE", "MASK")
    RETURN_NAMES = ("image", "mask")
    FUNCTION = "execute"
    CATEGORY = "one-node-flux-2-klein"

    def execute(self, image, bg_color, edge_shrink, edge_feather, fill_holes, bg_mode, keep_bg, keep_mask=None):
        import torch
        import numpy as np
        import cv2
        _h = (bg_color or "#ffffff").strip().lstrip("#")
        if len(_h) == 3:
            _h = _h[0]*2 + _h[1]*2 + _h[2]*2
        try:
            bg = np.array([int(_h[i:i+2], 16) for i in (0, 2, 4)], dtype=np.float32)
        except Exception:
            bg = np.array([255.0, 255.0, 255.0], dtype=np.float32)
        outs = []
        masks = []
        _solid = (bg_mode == "solid color")
        _col = bg / 255.0
        for i in range(image.shape[0]):
            arr = (image[i].cpu().numpy() * 255.0).clip(0, 255).astype(np.float32)
            if keep_mask is not None:
                # 涂抹抠图：涂哪里=保留哪里，涂抹蒙版本身即 alpha（不再乘 RMBG，否则 RMBG 判为背景处会被清零）
                km = keep_mask
                if km.ndim == 3:
                    km = km[i] if km.shape[0] > i else km[0]
                km = np.asarray(km.cpu().numpy() if hasattr(km, "cpu") else km, dtype=np.float32)
                if km.shape[0] != arr.shape[0] or km.shape[1] != arr.shape[1]:
                    km = cv2.resize(km, (arr.shape[1], arr.shape[0]), interpolation=cv2.INTER_LINEAR)
                a = np.clip(km, 0.0, 1.0)
            else:
                # RMBG-1.4 给出粗 alpha，再用引导滤波按原图结构精修边缘（篮网/发丝等）
                a = _fk_refine_alpha(arr / 255.0, _fk_rmbg_alpha(arr), r=90, eps=1e-3)
            if keep_bg:
                a = 1.0 - a
            if fill_holes:
                a = _fk_fill_holes(a > 0.5).astype(np.float32)
            # 边缘微调仅按用户设置，不强制自动模糊
            if edge_shrink > 0 or edge_feather > 0:
                _am = (a * 255.0).clip(0, 255).astype(np.uint8)
                if edge_shrink > 0:
                    _k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (edge_shrink * 2 + 1, edge_shrink * 2 + 1))
                    _am = cv2.erode(_am, _k)
                if edge_feather > 0:
                    _am = cv2.GaussianBlur(_am, (edge_feather * 2 + 1, edge_feather * 2 + 1), 0)
                a = _am.astype(np.float32) / 255.0
            rgb = arr / 255.0
            if _solid:
                _bg = np.zeros_like(rgb)
                _bg[:, :, 0] = _col[0]; _bg[:, :, 1] = _col[1]; _bg[:, :, 2] = _col[2]
                _a3 = a[:, :, None]
                _comp = rgb * _a3 + _bg * (1.0 - _a3)
                outs.append(np.concatenate([_comp, np.ones_like(a)[:, :, None]], axis=2))
            else:
                outs.append(np.concatenate([rgb, a[:, :, None]], axis=2))
            masks.append(a)
        out_img = torch.from_numpy(np.stack(outs, axis=0))
        out_mask = torch.from_numpy(np.stack(masks, axis=0))
        return (out_img, out_mask)


NODE_CLASS_MAPPINGS["FluxKleinWhiteCutout"] = FluxKleinWhiteCutout
NODE_DISPLAY_NAME_MAPPINGS["FluxKleinWhiteCutout"] = "One Node - White-Bg Cutout (no model)";

# ===================== Chat (local Ollama) =====================
# Lightweight proxy to a local Ollama server so the front-end assistant panel
# can talk to a small vision-language model (default qwen3-vl:8b-thinking) for prompt
# generation / rewriting. No API key, fully offline once the model is pulled.

_OLLAMA_BASE = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
_CHAT_DEFAULT_MODEL = os.environ.get("FLUX_KLEIN_CHAT_MODEL", "qwen3-vl:8b-thinking")


def _ensure_ollama_running():
    """Start the bundled Ollama as a detached process if it is not answering."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        root = os.path.abspath(os.path.join(here, '..', '..', '..'))
        exe = os.path.join(root, 'ollama-runtime', 'ollama.exe')
        models = os.path.join(root, 'ollama-models')
        if not os.path.isfile(exe) or not os.path.isdir(models):
            return False
        env = os.environ.copy()
        env['OLLAMA_MODELS'] = models
        env['OLLAMA_HOST'] = '127.0.0.1:11434'
        env['OLLAMA_KEEP_ALIVE'] = '5m'
        env['NO_PROXY'] = '127.0.0.1,localhost,::1'
        env['no_proxy'] = '127.0.0.1,localhost,::1'
        for k in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy'):
            env.pop(k, None)
        # Prefer the hidden VBS launcher so no console window pops up.
        vbs = os.path.join(root, 'Start_Ollama_Hidden.vbs')
        if os.path.isfile(vbs):
            wscript = os.path.join(os.environ.get('SystemRoot', 'C:\\Windows'),
                                   'System32', 'wscript.exe')
            flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            subprocess.Popen([wscript, '//B', '//Nologo', vbs], cwd=root, env=env,
                             creationflags=flags, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True)
            return True
        flags = 0x08000000 | 0x00000200
        subprocess.Popen([exe, 'serve'], cwd=root, env=env, creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
        return True
    except Exception:
        return False


async def _chat_status_route(request):
    import aiohttp
    model = (request.query.get("model") or _CHAT_DEFAULT_MODEL).strip()
    spawned = False
    last_err = ""
    for attempt in range(3):
        try:
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as sess:
                async with sess.get(_OLLAMA_BASE + "/api/tags") as resp:
                    if resp.status != 200:
                        raise RuntimeError("ollama /api/tags HTTP %s" % resp.status)
                    data = await resp.json()
                    names = [n for n in (m.get("name", "") for m in (data.get("models") or [])) if n]
                    has = any(n == model or n.split(":")[0] == model.split(":")[0] for n in names)
                    return web.json_response({"online": True, "models": names,
                                              "has_model": has, "default_model": model,
                                              "base": _OLLAMA_BASE, "spawned": spawned})
        except Exception as e:
            last_err = "%s: %s" % (type(e).__name__, str(e) or "(no detail)")
            if attempt == 0:
                spawned = _ensure_ollama_running()
                if spawned:
                    last_err += " (started bundled Ollama, retrying)"
                await _asyncio.sleep(3.0 if spawned else 0.6)
            else:
                await _asyncio.sleep(0.8)
    return web.json_response({"online": False, "models": [],
                              "has_model": False, "error": last_err,
                              "default_model": model, "spawned": spawned})


async def _chat_route(request):
    import aiohttp
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid JSON body"}, status=400)
    body = body or {}
    if (body.get("backend") or "local") == "cloud":
        return await _chat_route_cloud(request, body)
    messages = body.get("messages") or []
    if not isinstance(messages, list) or not messages:
        return web.json_response({"error": "no messages"}, status=400)
    model = (body.get("model") or _CHAT_DEFAULT_MODEL).strip()
    stream = bool(body.get("stream", False))
    # num_ctx 默认 8192：带图请求(系统提示+多轮历史+视觉token)常超过 Ollama 默认 4096 触发 400；可由请求 body 覆盖
    options = {"temperature": body.get("temperature", 0.7), "repeat_penalty": float(body.get("repeat_penalty", 1.1)), "num_predict": int(body.get("num_predict", 8192)), "num_ctx": int(body.get("num_ctx") or 8192)}
    payload = {"model": model, "messages": messages, "stream": stream, "think": bool(body.get("think", False)),
               "options": options,
               # 5 分钟：聊完自动让出显存，避免长期挤占 Flux 生图
               "keep_alive": os.environ.get("FLUX_KLEIN_KEEP_ALIVE", "5m")}
    try:
        async with aiohttp.ClientSession(trust_env=False) as sess:
            async with sess.post(_OLLAMA_BASE + "/api/chat", json=payload,
                                 timeout=aiohttp.ClientTimeout(total=300)) as resp:
                if resp.status != 200:
                    txt = await resp.text()
                    return web.json_response({"error": "ollama %s: %s" % (resp.status, txt[:500])},
                                             status=502)
                if not stream:
                    data = await resp.json()
                    msg = data.get("message") or {}
                    return web.json_response({"reply": msg.get("content", ""), "done": True})
                # Streaming: relay Ollama NDJSON lines straight to the browser.
                web_resp = web.StreamResponse(
                    status=200,
                    headers={"Content-Type": "application/x-ndjson",
                             "Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})
                await web_resp.prepare(request)
                async for chunk_bytes in resp.content.iter_any():
                    await web_resp.write(chunk_bytes)
                await web_resp.write_eof()
                return web_resp
    except aiohttp.ClientError as e:
        return web.json_response({"error": "ollama unreachable: %s" % e,
                                  "offline": True}, status=503)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def _chat_route_cloud(request, body):
    import aiohttp
    cfg = _load_config()
    base = (cfg.get("chat_cloud_base_url") or "").strip().rstrip("/")
    key = (cfg.get("chat_cloud_api_key") or "").strip()
    model = (body.get("model") or cfg.get("chat_cloud_model") or "").strip()
    if not base or not key:
        return web.json_response({"error": "\u4e91\u7aef\u672a\u914d\u7f6e\uff1a\u8bf7\u5728 AI \u52a9\u624b\u8bbe\u7f6e\u91cc\u586b\u5199 Base URL \u548c API Key"}, status=400)
    if not model:
        return web.json_response({"error": "\u4e91\u7aef\u672a\u586b\u5199\u6a21\u578b\u540d"}, status=400)
    messages = body.get("messages") or []
    oa_msgs = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role", "user")
        content = m.get("content", "") or ""
        imgs = m.get("images") or []
        if role == "system":
            oa_msgs.append({"role": "system", "content": content})
        elif not imgs:
            oa_msgs.append({"role": role, "content": content})
        else:
            parts = []
            if content:
                parts.append({"type": "text", "text": content})
            for im in imgs:
                if not isinstance(im, str) or not im:
                    continue
                url = im if im.startswith("data:") else ("data:image/png;base64," + im)
                parts.append({"type": "image_url", "image_url": {"url": url}})
            oa_msgs.append({"role": role, "content": parts})
    payload = {"model": model, "messages": oa_msgs, "stream": bool(body.get("stream", False))}
    if body.get("temperature") is not None:
        payload["temperature"] = float(body.get("temperature"))
    mp = body.get("num_predict")
    if mp and int(mp) > 0:
        payload["max_tokens"] = int(mp)
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    stream = bool(body.get("stream", False))
    try:
        async with aiohttp.ClientSession(trust_env=False) as sess:
            async with sess.post(base + "/chat/completions", json=payload, headers=headers,
                                 timeout=aiohttp.ClientTimeout(total=300)) as resp:
                if resp.status != 200:
                    txt = await resp.text()
                    return web.json_response({"error": "cloud %s: %s" % (resp.status, txt[:500])}, status=502)
                if not stream:
                    data = await resp.json()
                    ch = data.get("choices") or [{}]
                    _msg = ch[0].get("message") or {}
                    reply = _msg.get("content", "") or ""
                    _rc = _msg.get("reasoning_content") or _msg.get("reasoning") or ""
                    return web.json_response({"reply": reply, "thinking": _rc, "done": True})
                web_resp = web.StreamResponse(
                    status=200,
                    headers={"Content-Type": "application/x-ndjson",
                             "Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})
                await web_resp.prepare(request)
                buf = ""
                async for chunk_bytes in resp.content.iter_any():
                    buf += chunk_bytes.decode("utf-8", "ignore")
                    while chr(10) in buf:
                        line, buf = buf.split(chr(10), 1)
                        line = line.strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            await web_resp.write(('{"done": true}' + chr(10)).encode("utf-8"))
                            continue
                        try:
                            j = json.loads(data)
                        except Exception:
                            continue
                        d0 = (j.get("choices") or [{}])[0]
                        delta = d0.get("delta") or {}
                        c = delta.get("content")
                        rc = delta.get("reasoning_content") or delta.get("reasoning")
                        if rc:
                            await web_resp.write((json.dumps({"message": {"thinking": rc}}) + chr(10)).encode("utf-8"))
                        if c:
                            await web_resp.write((json.dumps({"message": {"content": c}}) + chr(10)).encode("utf-8"))
                await web_resp.write_eof()
                return web_resp
    except aiohttp.ClientError as e:
        return web.json_response({"error": "cloud unreachable: %s" % e, "offline": True}, status=503)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


@PromptServer.instance.routes.get("/flux_klein/chat_cloud")
async def chat_cloud_get(request):
    cfg = _load_config()
    return web.json_response({
        "enabled": bool(cfg.get("chat_cloud_enabled")),
        "base_url": cfg.get("chat_cloud_base_url", ""),
        "model": cfg.get("chat_cloud_model", ""),
        "has_key": bool(cfg.get("chat_cloud_api_key")),
    })


@PromptServer.instance.routes.post("/flux_klein/chat_cloud")
async def chat_cloud_post(request):
    try:
        patch = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "invalid payload"}, status=400)
    if not isinstance(patch, dict):
        return web.json_response({"ok": False, "error": "invalid payload"}, status=400)
    allowed = {"chat_cloud_enabled", "chat_cloud_base_url", "chat_cloud_model", "chat_cloud_api_key"}
    clean = {k: v for k, v in patch.items() if k in allowed}
    if "chat_cloud_api_key" in clean and not clean["chat_cloud_api_key"]:
        clean.pop("chat_cloud_api_key")
    if patch.get("chat_cloud_clear"):
        clean["chat_cloud_base_url"] = ""
        clean["chat_cloud_model"] = ""
        clean["chat_cloud_api_key"] = ""
        clean["chat_cloud_enabled"] = False
    _save_config(clean)
    return web.json_response({"ok": True})


PromptServer.instance.routes.get("/flux_klein/chat_status")(_chat_status_route)
PromptServer.instance.routes.post("/flux_klein/chat")(_chat_route)

# ===================== VRAM helpers / one-click release =====================

def _vram_stat():
    """Used/free/total MiB from nvidia-smi (authoritative), torch as fallback."""
    try:
        out = subprocess.run(
            ["nvidia-smi.exe", "--query-gpu=memory.used,memory.free,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=6,
            creationflags=0x08000000)  # CREATE_NO_WINDOW
        line = (out.stdout or "").strip().splitlines()[0]
        used, free, total = [int(x.strip()) for x in line.split(",")[:3]]
        return {"used_mb": used, "free_mb": free, "total_mb": total, "src": "nvidia-smi"}
    except Exception:
        pass
    try:
        import torch
        if torch.cuda.is_available():
            free_b, total_b = torch.cuda.mem_get_info()
            return {"used_mb": int(round((total_b - free_b) / 1048576)),
                    "free_mb": int(round(free_b / 1048576)),
                    "total_mb": int(round(total_b / 1048576)), "src": "torch"}
    except Exception:
        pass
    return {}


async def _ollama_unload_all():
    """Returns (freed, ps_ok). If /api/ps unreadable, do NOT blindly load models."""
    import aiohttp
    freed, ps_ok = [], True
    try:
        async with aiohttp.ClientSession(trust_env=False) as sess:
            names = []
            try:
                async with sess.get(_OLLAMA_BASE + "/api/ps",
                                    timeout=aiohttp.ClientTimeout(total=8)) as resp:
                    data = await resp.json()
                    for m in (data.get("models") or []):
                        n = m.get("name") or m.get("model")
                        if n:
                            names.append(n)
            except Exception:
                ps_ok = False
            for n in names:
                try:
                    async with sess.post(_OLLAMA_BASE + "/api/generate",
                                         json={"model": n, "keep_alive": 0},
                                         timeout=aiohttp.ClientTimeout(total=25)) as r2:
                        await r2.read()
                        freed.append(n)
                except Exception:
                    pass
    except Exception:
        ps_ok = False
    return freed, ps_ok


async def _free_vram_route(request):
    """Unload every model Ollama keeps resident so ComfyUI gets the VRAM back."""
    import aiohttp
    freed, ps_ok = await _ollama_unload_all()
    if _HYMT3_LLM is not None:
        _hymt3_unload()
        freed.append("Hy-MT3")
    return web.json_response({"ok": True, "freed": freed,
                              "ollama_ps_ok": ps_ok, "error": ""})


async def _purge_vram_route(request):
    """One-click VRAM cache release. mode=cache keeps Flux weights; mode=full unloads all."""
    import gc
    mode = (request.query.get("mode") or "cache").strip().lower()
    if mode not in ("cache", "full"):
        mode = "cache"
    before = _vram_stat()
    steps, errors = [], []
    if mode == "full":
        try:
            import comfy.model_management as mm
            mm.unload_all_models()
            steps.append("comfy.unload_all_models")
        except Exception as e:
            errors.append("unload_all_models: %s" % e)
    try:
        import torch
        if torch.cuda.is_available():
            try:
                import comfy.model_management as mm
                mm.soft_empty_cache(force=True)
                steps.append("comfy.soft_empty_cache")
            except Exception:
                torch.cuda.empty_cache()
                steps.append("torch.empty_cache")
            gc.collect()
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
            steps.append("gc+cuda.empty_cache+ipc_collect")
        else:
            errors.append("CUDA unavailable")
    except Exception as e:
        errors.append("torch: %s" % e)
    freed_ollama, ollama_ps_ok = await _ollama_unload_all()
    if freed_ollama:
        steps.append("ollama.unload(%s)" % ", ".join(freed_ollama))
    if _HYMT3_LLM is not None:
        _hymt3_unload()
        steps.append("hymt3.unload")
    await _asyncio.sleep(0.6)
    after = _vram_stat()
    freed_mb = None
    if before.get("used_mb") is not None and after.get("used_mb") is not None:
        freed_mb = before["used_mb"] - after["used_mb"]
    return web.json_response({"ok": True, "mode": mode, "steps": steps,
                              "ollama_freed": freed_ollama, "ollama_ps_ok": ollama_ps_ok,
                              "before": before, "after": after, "freed_mb": freed_mb,
                              "error": "; ".join(errors)})


PromptServer.instance.routes.post("/flux_klein/free_vram")(_free_vram_route)
PromptServer.instance.routes.post("/flux_klein/purge_vram")(_purge_vram_route)

# ===================== Favorites export / import =====================
# Bundle all favorited gallery images (+ their metadata sidecars) into one zip,
# and restore them on another machine. Mirrors the prompt-preset export/import UX.

@PromptServer.instance.routes.get('/flux_klein/favorites_export')
async def favorites_export(request):
    try:
        output_dir = _get_output_dir()
        subf_dir = os.path.normpath(_safe_resolve_output_path(output_dir, SUBFOLDER))
        fav_names = sorted(_load_favorites())
        buf = _fk_io.BytesIO()
        added = 0
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for name in fav_names:
                img = os.path.join(subf_dir, name)
                if not os.path.isfile(img):
                    continue
                zf.write(img, arcname=name)
                added += 1
                for mp in (_meta_path(img), _meta_path_legacy(img)):
                    if os.path.isfile(mp):
                        zf.write(mp, arcname=os.path.join('metadata', os.path.basename(mp)))
                        break
            zf.writestr('favorites.json', json.dumps(fav_names, ensure_ascii=False, indent=2))
        data = buf.getvalue()
        fname = 'flux-klein-favorites-' + time.strftime('%Y-%m-%d') + '.zip'
        return web.Response(body=data, content_type='application/zip', headers={'Content-Disposition': 'attachment; filename=' + chr(34) + fname + chr(34), 'X-FK-Count': str(added)})
    except Exception as e:
        print('[FluxKlein] favorites_export error: ' + str(e))
        return web.json_response({'ok': False, 'error': str(e)}, status=500)


@PromptServer.instance.routes.post('/flux_klein/favorites_import')
async def favorites_import(request):
    try:
        reader = await request.multipart()
        raw = None
        mode = 'merge'
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == 'file':
                raw = await part.read(decode=False)
            elif part.name == 'mode':
                mode = (await part.read(decode=True)).decode('utf-8', 'ignore').strip() or 'merge'
        if not raw:
            return web.json_response({'ok': False, 'error': 'no file'}, status=400)
        output_dir = _get_output_dir()
        subf_dir = os.path.normpath(_safe_resolve_output_path(output_dir, SUBFOLDER))
        meta_dir = os.path.join(subf_dir, 'metadata')
        os.makedirs(meta_dir, exist_ok=True)
        imported = []
        zf = zipfile.ZipFile(_fk_io.BytesIO(raw))
        for info in zf.infolist():
            if info.is_dir():
                continue
            arc = info.filename.replace(chr(92), '/')
            base = os.path.basename(arc)
            if not base:
                continue
            low = base.lower()
            if arc.startswith('metadata/') or '/metadata/' in arc:
                if low.endswith('.json'):
                    with open(os.path.join(meta_dir, base), 'wb') as f:
                        f.write(zf.read(info))
            elif low.endswith('.png'):
                with open(os.path.join(subf_dir, base), 'wb') as f:
                    f.write(zf.read(info))
                imported.append(base)
        if mode == 'replace':
            _save_favorites(set(imported))
        else:
            for nm in imported:
                _favorites_add(nm)
        return web.json_response({'ok': True, 'imported': len(imported)})
    except Exception as e:
        print('[FluxKlein] favorites_import error: ' + str(e))
        return web.json_response({'ok': False, 'error': str(e)}, status=500)


# ===================== One-click restart / shutdown =====================
# Spawn the bundled service scripts as fully detached processes so they survive
# the ComfyUI server they are about to kill.

_SVC_DIR = os.path.dirname(os.path.abspath(__file__))


def _spawn_detached(script):
    import subprocess, sys
    py = sys.executable
    path = os.path.join(_SVC_DIR, script)
    DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([py, path], cwd=_SVC_DIR, creationflags=DETACHED,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL)


async def _restart_route(request):
    try:
        _spawn_detached("restart_service.py")
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=500)


async def _shutdown_route(request):
    try:
        _spawn_detached("shutdown_service.py")
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=500)


PromptServer.instance.routes.post("/flux_klein/restart")(_restart_route)
PromptServer.instance.routes.post("/flux_klein/shutdown")(_shutdown_route)


# ===================== One-click auto-update =====================
# 后端自更新：优先用本地已有更新包（update_tool / 下载文件夹），没有就联网从
# GitHub Releases 拉最新版；解压后按 manifest 校验 SHA256，备份当前插件，再覆盖
# plugin/ 与 root/ 文件。clear_zip 选项决定是否删除用过的本地安装包。覆盖完成后
# 由前端再调用 /flux_klein/restart 重启后端加载新代码。
FK_REPO_API = "https://api.github.com/repos/2026LEUNGKUNG/one-node-flux-2-klein/releases/latest"


async def _apply_update_route(request):
    import aiohttp, hashlib, tempfile
    clear_zip = False
    try:
        _b = await request.json()
        clear_zip = bool(_b.get("clear_zip"))
    except Exception:
        pass
    root = os.path.abspath(os.path.join(NODE_DIR, '..', '..', '..'))
    tool_dir = os.path.join(root, 'update_tool')
    dl_dir = os.path.join(os.path.expanduser('~'), 'Downloads')
    tmpdir = None
    try:
        zip_path = None
        for d in (tool_dir, dl_dir):
            if os.path.isdir(d):
                cands = glob.glob(os.path.join(d, 'FluxKlein_Update_*.zip'))
                if cands:
                    zip_path = max(cands, key=os.path.getmtime)
                    break
        from_local = zip_path is not None
        tmpdir = tempfile.mkdtemp(prefix='fkupd_')
        if not from_local:
            async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=300)) as sess:
                async with sess.get(FK_REPO_API, headers={"User-Agent": "fk-update"}) as resp:
                    if resp.status != 200:
                        return web.json_response({"ok": False, "error": "Releases API HTTP %s" % resp.status})
                    rel = await resp.json(content_type=None)
                asset = None
                for a in (rel.get("assets") or []):
                    nm = str(a.get("name", ""))
                    if nm.startswith("FluxKlein_Update_") and nm.endswith(".zip"):
                        asset = a
                        break
                if not asset:
                    return web.json_response({"ok": False, "error": "GitHub Releases 上没有更新包"})
                zip_path = os.path.join(tmpdir, asset["name"])
                async with sess.get(asset["browser_download_url"], headers={"User-Agent": "fk-update"}) as dl:
                    if dl.status != 200:
                        return web.json_response({"ok": False, "error": "下载 HTTP %s" % dl.status})
                    with open(zip_path, "wb") as fh:
                        async for chunk in dl.content.iter_chunked(1 << 20):
                            fh.write(chunk)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(tmpdir)
        mpath = os.path.join(tmpdir, 'manifest.json')
        if not os.path.exists(mpath):
            return web.json_response({"ok": False, "error": "更新包缺少 manifest.json"})
        with open(mpath, encoding="utf-8-sig") as fh:
            man = json.load(fh)
        files = man.get("files") or []
        for f in files:
            sp = os.path.join(tmpdir, f["path"].replace('/', os.sep))
            if not os.path.exists(sp):
                return web.json_response({"ok": False, "error": "缺文件 " + f["path"]})
            with open(sp, 'rb') as fh:
                h = hashlib.sha256(fh.read()).hexdigest().upper()
            if h != str(f["hash"]).upper():
                return web.json_response({"ok": False, "error": "校验不符 " + f["path"]})
        bk_dir = os.path.join(root, 'update_backup')
        os.makedirs(bk_dir, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        bk = os.path.join(bk_dir, 'plugin_backup_' + stamp + '.zip')
        with zipfile.ZipFile(bk, 'w', zipfile.ZIP_DEFLATED) as zf:
            for dp, dn, fn in os.walk(NODE_DIR):
                if '__pycache__' in dp:
                    continue
                for name in fn:
                    fp = os.path.join(dp, name)
                    zf.write(fp, os.path.relpath(fp, NODE_DIR))
        for f in files:
            sp = os.path.join(tmpdir, f["path"].replace('/', os.sep))
            p = f["path"]
            if p.startswith('plugin/'):
                dst = os.path.join(NODE_DIR, p[len('plugin/'):].replace('/', os.sep))
            elif p.startswith('root/'):
                dst = os.path.join(root, p[len('root/'):].replace('/', os.sep))
            else:
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(sp, dst)
        result = {"ok": True, "version": man.get("version", ""), "backup": os.path.basename(bk)}
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)
        if from_local and zip_path and os.path.exists(zip_path):
            if clear_zip:
                try:
                    os.remove(zip_path)
                    result["zip_removed"] = True
                except Exception:
                    result["zip_removed"] = False
            else:
                result["zip_kept"] = True
                result["zip_path"] = zip_path
        return web.json_response(result)
    except Exception as e:
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)
        return web.json_response({"ok": False, "error": str(e)}, status=500)


PromptServer.instance.routes.post("/flux_klein/apply_update")(_apply_update_route)

@PromptServer.instance.routes.post("/flux_klein/color_transfer")
async def _color_transfer_route(request):
    """参考图色彩迁移：Reinhard 统计迁移，亮度（L）完全保留。
    LAB 空间中 a/b 通道的均值和标准差对齐到参考图，L 原样保留。
    这样色彩真正跟随参考图（统计分布对齐），而光影结构不变。
    strength 为 0~1：0 保持原样，1 完全按参考图统计量迁移。"""
    try:
        import numpy as np, cv2
        data = await request.post()
        orig_file = data.get("original")
        ref_file = data.get("reference")
        try:
            strength = float(data.get("strength", 1))
        except Exception:
            strength = 1.0
        strength = max(0.0, min(1.0, strength))
        if orig_file is None or ref_file is None:
            return web.json_response({"ok": False, "error": "missing original/reference"}, status=400)

        def _read_upload(f):
            raw = f.file.read() if hasattr(f, "file") else f.body
            arr = np.frombuffer(raw, np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError("decode failed")
            return img

        orig = _read_upload(orig_file)
        ref = _read_upload(ref_file)

        # 统一最长边，避免超大图拖慢
        def _cap(img, max_side=1600):
            h, w = img.shape[:2]
            sc = min(1.0, max_side / float(max(h, w)))
            if sc < 1.0:
                img = cv2.resize(img, (max(1, int(round(w * sc))), max(1, int(round(h * sc)))), interpolation=cv2.INTER_AREA)
            return img
        orig = _cap(orig)
        ref = _cap(ref)

        # RGB -> LAB (float32)
        orig_lab = cv2.cvtColor(orig, cv2.COLOR_BGR2LAB).astype(np.float32)
        ref_lab = cv2.cvtColor(ref, cv2.COLOR_BGR2LAB).astype(np.float32)

        # 全局统计：色度（a/b 相对中性的距离均值）与 a/b 均值（色温/色调）
        def _chroma_map(lab):
            return np.sqrt((lab[:, :, 1] - 128.0) ** 2 + (lab[:, :, 2] - 128.0) ** 2)
        oc = float(_chroma_map(orig_lab).mean())
        rc = float(_chroma_map(ref_lab).mean())
        # 饱和比例：参考图比原图艳多少倍；限幅防过艳
        sat_ratio = min(rc / max(oc, 1e-6), 2.2)
        # 色温/色调偏移：参考图 a/b 均值减原图 a/b 均值
        da = float(ref_lab[:, :, 1].mean()) - float(orig_lab[:, :, 1].mean())
        db = float(ref_lab[:, :, 2].mean()) - float(orig_lab[:, :, 2].mean())

        # ===== Reinhard 统计迁移：a/b 通道对齐参考图均值和标准差 =====
        L = orig_lab[:, :, 0]
        A = orig_lab[:, :, 1]
        B = orig_lab[:, :, 2]
        rA = ref_lab[:, :, 1]
        rB = ref_lab[:, :, 2]

        # 统计量
        A_o, A_os = A.mean(), max(A.std(), 1e-6)
        B_o, B_os = B.mean(), max(B.std(), 1e-6)
        A_r, A_rs = rA.mean(), rA.std()
        B_r, B_rs = rB.mean(), rB.std()

        # 映射：均值对齐 + 标准差对齐，strength 插值
        A_mapped = (A - A_o) * (A_rs / A_os) + A_r
        B_mapped = (B - B_o) * (B_rs / B_os) + B_r
        A_new = A * (1.0 - strength) + A_mapped * strength
        B_new = B * (1.0 - strength) + B_mapped * strength

        # clip 到 LAB 范围 [0, 255]
        Ap = np.clip(A_new, 0, 255)
        Bp = np.clip(B_new, 0, 255)

        out_lab = np.stack([L, Ap, Bp], axis=-1).astype(np.float32)
        out_lab = np.clip(out_lab, 0, 255)
        out_bgr = cv2.cvtColor(out_lab.astype(np.uint8), cv2.COLOR_LAB2BGR)

        ok, buf = cv2.imencode(".png", out_bgr)
        if not ok:
            return web.json_response({"ok": False, "error": "encode failed"}, status=500)
        png_bytes = buf.tobytes()

        # 保存到 input 目录，返回 /view URL
        input_dir = Path(folder_paths.get_input_directory()).resolve()
        os.makedirs(str(input_dir), exist_ok=True)
        name = "fk_tone_%s.png" % uuid.uuid4().hex[:12]
        with open(str(input_dir / name), "wb") as fh:
            fh.write(png_bytes)
        return web.json_response({"ok": True, "name": name, "subfolder": ""})
    except Exception as e:
        print("[FluxKlein] color_transfer error: %s" % e)
        return web.json_response({"ok": False, "error": str(e)}, status=500)

