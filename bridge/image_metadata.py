"""Portable generation details and Civitai infotext for saved images."""

import hashlib
import io
import json
import re
import struct
import zlib
from functools import lru_cache
from math import isfinite
from pathlib import PureWindowsPath

from PIL import Image

from .studio.model_downloads import model_roots
from .workflows.workflow import is_link

PNG_HEADER = b"\x89PNG\r\n\x1a\n"
PORTABLE_KEY = "astrbot_generation"
PORTABLE_EXIF = 0xC7F0
USER_COMMENT = 0x9286
EXIF_IFD = 0x8769
MAX_METADATA = 512 * 1024
MODEL_FIELDS = {
    "ckpt_name": "checkpoints", "unet_name": "diffusion_models", "gguf_name": "diffusion_models",
    "clip_name": "text_encoders", "clip_name1": "text_encoders", "clip_name2": "text_encoders",
    "clip_name3": "text_encoders", "clip_name4": "text_encoders", "vae_name": "vae",
    "control_net_name": "controlnet",
}
PRIMARY_MODELS = {"checkpoints", "diffusion_models"}
QUOTED_VALUE = re.compile(r'[,"\r\n]')
CONTROL_FIELDS = ("type", "mode", "profile", "strength", "start_percent", "end_percent", "preprocessor",
                  "model", "resolution", "detect_body", "detect_hand", "detect_face")
NODE_ID = re.compile(r"[\w:.-]{1,96}")
PRIVATE_INPUT = re.compile(r"token|key|secret|password|credential|auth|path|url|filename|upload", re.I)
NODE_TEXT_FIELDS = {
    "sampler_name", "scheduler", "add_noise", "return_with_leftover_noise", "upscale_method", "interpolation",
    "crop", "method", "mode", "device", "weight_dtype", "detect_body", "detect_hand", "detect_face",
}
PARAMETER_OUTPUTS = ("seed", "steps", "cfg", "sampler", "scheduler", "denoise")
PRIMITIVE_VALUES = {
    "PrimitiveInt": "value", "PrimitiveFloat": "value", "easy int": "value", "easy float": "value",
    "SeedNode": "seed", "Seed (rgthree)": "seed", "easy seed": "seed", "easy showAnything": "anything",
}
SAMPLER_NAMES = {
    "euler_ancestral": "Euler a", "euler": "Euler", "heun": "Heun", "ddim": "DDIM",
    "lms": "LMS", "uni_pc": "UniPC", "dpmpp_2m": "DPM++ 2M", "dpmpp_2m_sde": "DPM++ 2M SDE",
    "dpmpp_sde": "DPM++ SDE", "dpmpp_2s_ancestral": "DPM++ 2S a", "dpmpp_3m_sde": "DPM++ 3M SDE",
}


def _filename(value):
    if not isinstance(value, str) or not 0 < len(value) <= 512 or re.search(r'[<>:"|?*\x00-\x1f]', value):
        return None
    path = PureWindowsPath(value)
    return path.as_posix() if path.parts and not path.anchor and ".." not in path.parts and path.name.lower() != "none" else None


@lru_cache(maxsize=256)
def _model_sha256(path, version):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    if _version(path) == version:
        return digest.hexdigest()
    return None


def _version(path):
    stamp = path.stat()
    return stamp.st_dev, stamp.st_ino, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns


def _model_hash(workspace, category, name, roots):
    if workspace is None:
        return None
    try:
        if category not in roots:
            roots[category] = model_roots(workspace, category)
        suffixes = ("",) if PureWindowsPath(name).suffix else ("", ".safetensors", ".ckpt", ".pt")
        matches = set()
        for root in roots[category]:
            for suffix in suffixes:
                candidate = (root / (name + suffix)).resolve()
                if candidate.is_relative_to(root) and candidate.is_file():
                    matches.add(candidate)
        if len(matches) == 1:
            path = matches.pop()
            return _model_sha256(path, _version(path))
    except (OSError, ValueError):
        pass
    return None


def _ancestors(graph, root, *, cap=None):
    seen, ordered, pending = set(), [], [(root, False)]
    while pending:
        key, expanded = pending.pop()
        if expanded:
            ordered.append(key)
        elif (key not in seen and (cap is None or len(seen) < cap)
              and isinstance(graph.get(key), dict) and isinstance(graph[key].get("inputs"), dict)):
            seen.add(key)
            pending.append((key, True))
            pending.extend((str(link[0]), False) for link in reversed(tuple(graph[key]["inputs"].values())) if is_link(link))
    return ordered


def _linked(graph, value):
    return graph.get(str(value[0]), {}) if is_link(value) else {}


def _value(graph, value):
    seen = set()
    while is_link(value):
        node_id, port = str(value[0]), value[1]
        if (node_id, port) in seen:
            return None
        seen.add((node_id, port))
        node = graph.get(node_id, {})
        kind = node.get("class_type")
        field = PRIMITIVE_VALUES.get(kind) if port == 0 else None
        if kind == "Input Parameters (Image Saver)" and 0 <= port < len(PARAMETER_OUTPUTS):
            field = PARAMETER_OUTPUTS[port]
        value = node.get("inputs", {}).get(field) if field else None
    return value


def _sampler(graph, key):
    node = graph[key]
    kind, inputs = node["class_type"], node["inputs"]
    if not ("sampler_name" in inputs and "steps" in inputs or kind in {"SamplerCustom", "SamplerCustomAdvanced"}):
        return None
    values = {field: _value(graph, inputs.get(field)) for field in (
        "steps", "cfg", "scheduler", "denoise", "start_at_step", "end_at_step", "add_noise",
    )}
    values["sampler"] = _value(graph, inputs.get("sampler_name"))
    values["seed"] = _value(graph, inputs.get("seed", inputs.get("noise_seed")))
    if kind in {"SamplerCustom", "SamplerCustomAdvanced"}:
        selector = _linked(graph, inputs.get("sampler")).get("inputs", {})
        if "sampler" in selector:
            selector = _linked(graph, selector["sampler"]).get("inputs", {})
        values["sampler"] = _value(graph, selector.get("sampler_name"))
        scheduler = _linked(graph, inputs.get("sigmas"))
        plan = scheduler.get("inputs", {})
        for field in ("steps", "scheduler", "denoise"):
            values[field] = _value(graph, plan.get(field))
        if scheduler.get("class_type") == "SDTurboScheduler":
            values["scheduler"] = "SD Turbo"
        if scheduler.get("class_type") == "ManualSigmas" and isinstance(plan.get("sigmas"), str):
            try:
                sigmas = [float(part) for part in plan["sigmas"].split(",")]
                if len(sigmas) > 1 and all(map(isfinite, sigmas)):
                    values.update(steps=len(sigmas) - 1, scheduler="Manual Sigmas")
            except ValueError:
                pass
        if kind == "SamplerCustomAdvanced":
            noise = _linked(graph, inputs.get("noise")).get("inputs", {})
            guider = _linked(graph, inputs.get("guider")).get("inputs", {})
            values["seed"] = _value(graph, noise.get("noise_seed"))
            values["cfg"] = _value(graph, guider.get("cfg", guider.get("cfg_conds")))
    if type(values["seed"]) is int and values["seed"] >= 0:
        values["seed"] = str(values["seed"])
    return {
        "node": key, "type": kind,
        **{field: value for field, value in values.items()
           if type(value) in (int, bool) or isinstance(value, str) and len(value) <= 128
           or type(value) is float and isfinite(value)},
    }


def _models(graph, ancestors):
    found = {}
    for key in ancestors:
        node = graph[key]
        for field, value in node["inputs"].items():
            category = MODEL_FIELDS.get(field)
            if field == "model_name" and node["class_type"] == "UpscaleModelLoader":
                category = "upscale_models"
            if category and (name := _filename(value)):
                found[(category, name)] = {"kind": category, "name": name, "node": key}
    return list(found.values())


def generation_prompts(graph, fields):
    """Read the exact text from the prompt inputs mapped by the workflow."""
    prompts = {}
    for role in ("positive", "negative"):
        pairs = fields.get(role) if isinstance(fields, dict) else None
        if not isinstance(pairs, (list, tuple)):
            continue
        values = []
        for pair in pairs:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not all(isinstance(part, str) for part in pair):
                continue
            node, key = pair
            entry = graph.get(node)
            inputs = entry.get("inputs") if isinstance(entry, dict) else None
            value = inputs.get(key) if isinstance(inputs, dict) else None
            if isinstance(value, str) and value.strip() and value not in values:
                values.append(value)
        if values:
            prompts[role] = values
    return prompts


def legacy_generation_prompts(graph, output):
    def text_nodes(nodes):
        return [
            (key, field) for key in nodes
            if str(graph[key].get("class_type", "")).startswith("CLIPTextEncode")
            for field in ("text", "text_g", "text_l") if field in graph[key]["inputs"]
        ]

    ancestors = _ancestors(graph, output)
    fields = {}
    for role in ("positive", "negative"):
        branches = [str(link[0]) for node in ancestors if is_link(link := graph[node]["inputs"].get(role))]
        fields[role] = text_nodes(dict.fromkeys(key for branch in branches for key in _ancestors(graph, branch)))
    prompts = generation_prompts(graph, fields)
    if not prompts:
        history = generation_prompts(graph, {"positive": text_nodes(ancestors)})
        if "positive" in history:
            prompts["historical"] = history["positive"]
    return prompts


def image_metadata(graph, output, *, workflow, seed, prompt_fields, loras, preset=None, config=None, features=(),
                   reference_info=None, created=None, workspace=None, roots=None):
    """Take the public details from the actual execution graph for one output."""
    ancestors = _ancestors(graph, output)
    samplers = [row for key in ancestors if (row := _sampler(graph, key))]
    models = _models(graph, ancestors)
    main = samplers[0] if samplers else {}
    source = graph.get(main.get("node"), {}).get("inputs", {})
    model = next((source[field] for field in ("model", "basic_pipe", "detailer_pipe", "guider") if is_link(source.get(field))), None)
    primary = next((row["name"] for row in _models(graph, _ancestors(graph, str(model[0])))
                    if row["kind"] in PRIMARY_MODELS), None) if model else None
    primary = primary or next((row["name"] for row in models if row["kind"] in PRIMARY_MODELS), None)
    roots = {} if roots is None else roots
    for row in models:
        if row["name"] == primary and row["kind"] in PRIMARY_MODELS:
            row["primary"] = True
            if digest := _model_hash(workspace, row["kind"], primary, roots):
                row["sha256"] = digest
            break
    local_loras = []
    for row in loras:
        if name := _filename(row["name"]):
            entry = {**row, "name": name}
            if digest := _model_hash(workspace, "loras", name, roots):
                entry["sha256"] = digest
            local_loras.append(entry)
    generation = {"workflow": workflow, "loras": local_loras, "models": models, "samplers": samplers}
    if seed is not None:
        generation["seed"] = str(seed)
    if preset and preset.get("name"):
        generation["preset"] = {"name": preset["name"]}
    if config:
        generation["workflow_config"] = config
    if features:
        generation["task_features"] = [
            {**_public_fields(row, ("id", "title")), **({"control": _public_fields(row["control"], CONTROL_FIELDS)}
                                                       if isinstance(row.get("control"), dict) else {})}
            for row in features if isinstance(row.get("title"), str)
        ]
    if isinstance(reference_info, dict) and isinstance(source := reference_info.get("generation"), dict):
        inherited = source.get("inherited")
        previous = [source, *(inherited[:7] if isinstance(inherited, list) else ())]
        generation["inherited"] = [summary for row in previous if isinstance(row, dict) and (summary := _source_summary(row))]
    prompts = generation_prompts({key: graph[key] for key in ancestors}, prompt_fields)
    return {"version": 1, "generation": generation, "prompts": prompts, "created": created}


def _infotext(metadata, size):
    generation = metadata["generation"]
    prompts = metadata["prompts"]
    positive = "\n".join(prompts.get("positive", ())).strip()
    negative = "\n".join(prompts.get("negative", ())).strip()
    stages = generation["samplers"]
    main = stages[0] if stages else {}
    primary = next((row for row in generation["models"] if row.get("primary")), {})
    hashes, lora_hashes = {}, {}
    if digest := primary.get("sha256"):
        hashes["model"] = digest[:10]
    existing_loras = {name.casefold() for name in re.findall(r"<lora:([^:>]+):", positive, re.I)}
    tags = []
    for row in generation["loras"]:
        name = PureWindowsPath(row["name"]).stem
        if not re.search(r"[:,<>]", name):
            if row.get("model") and name.casefold() not in existing_loras:
                tags.append(f"<lora:{name}:{row['model']}>")
                existing_loras.add(name.casefold())
            if digest := row.get("sha256"):
                lora_hashes[name] = digest[:10]
                hashes[f"lora:{name}"] = digest[:10]
    if tags:
        positive = " ".join((positive, *tags)).strip()
    sampler = main.get("sampler")
    fields = {
        "Steps": main.get("steps"), "Sampler": SAMPLER_NAMES.get(sampler, sampler), "Schedule type": main.get("scheduler"),
        "CFG scale": main.get("cfg"), "Seed": main.get("seed", generation.get("seed")),
        "Size": f"{size[0]}x{size[1]}", "Model hash": hashes.get("model"),
        "Model": PureWindowsPath(primary["name"]).stem if primary else None,
        "Denoising strength": main.get("denoise"), "Hashes": hashes or None,
        "Lora hashes": ", ".join(f"{name}: {hash_}" for name, hash_ in lora_hashes.items()) if lora_hashes else None,
    }
    details = ", ".join(
        f"{key}: {json.dumps(value, ensure_ascii=False) if isinstance(value, dict) or isinstance(value, str) and QUOTED_VALUE.search(value) else value}"
        for key, value in fields.items() if value is not None and value != ""
    )
    return f"{positive}\nNegative prompt: {negative}\n{details}"


def _png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def _png_metadata(data, text, payload):
    result = bytearray(PNG_HEADER)
    fields = {PORTABLE_KEY.encode(): b"\0\1\0\0\0" + zlib.compress(payload)}
    if text is not None:
        fields[b"parameters"] = b"\0\0\0\0\0" + text.encode("utf-8")
    index = len(PNG_HEADER)
    inserted = False
    while index + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, index)
        end = index + 12 + length
        if end > len(data):
            break
        if kind == b"IDAT" and not inserted:
            for key, value in fields.items():
                result.extend(_png_chunk(b"iTXt", key + value))
            inserted = True
        if kind == b"IEND" and length == 0 and inserted:
            result.extend(data[index:])
            return bytes(result)
        if not (kind in {b"tEXt", b"zTXt", b"iTXt"}
                and data[index + 8:min(index + 8 + length, index + 8 + 25)].split(b"\0", 1)[0]
                in fields):
            result.extend(memoryview(data)[index:end])
        index = end
    raise ValueError("Incomplete PNG image")


def _jpeg_metadata(data, exif):
    if len(exif) > 65533:
        raise ValueError("JPEG EXIF segment would be too large")
    result = bytearray(data[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif)
    index = 2
    while index + 4 <= len(data) and data[index] == 255:
        start = index
        while index < len(data) and data[index] == 255:
            index += 1
        if index >= len(data):
            break
        marker = data[index]
        if marker == 0xDA:
            result.extend(memoryview(data)[start:])
            return bytes(result)
        if index + 3 > len(data):
            break
        length = struct.unpack_from(">H", data, index + 1)[0]
        end = index + 1 + length
        if length < 2 or end > len(data):
            break
        if marker != 0xE1 or data[index + 3:index + 9] != b"Exif\0\0":
            result.extend(memoryview(data)[start:end])
        index = end
    raise ValueError("Incomplete JPEG image")


def _riff_chunk(kind, data):
    return kind + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)


def _webp_metadata(data, exif, size, alpha):
    index, flags, chunks = 12, 0x08, []
    if struct.unpack_from("<I", data, 4)[0] + 8 != len(data):
        raise ValueError("Invalid WebP size")
    extension = None
    while index + 8 <= len(data):
        kind, length = struct.unpack_from("<4sI", data, index)
        end = index + 8 + length + length % 2
        if end > len(data):
            raise ValueError("Incomplete WebP chunk")
        if kind == b"VP8X":
            extension = data[index + 8:index + 8 + length]
            if len(extension) != 10:
                raise ValueError("Invalid WebP extended header")
        elif kind != b"EXIF":
            chunks.append((kind, memoryview(data)[index:end]))
        index = end
    if index != len(data):
        raise ValueError("Incomplete WebP image")
    if extension:
        extension = bytes([extension[0] | flags]) + extension[1:]
    else:
        flags |= 0x10 if alpha else 0
        flags |= 0x20 if any(kind == b"ICCP" for kind, _ in chunks) else 0
        flags |= 0x04 if any(kind == b"XMP " for kind, _ in chunks) else 0
        extension = bytes([flags, 0, 0, 0]) + b"".join((length - 1).to_bytes(3, "little") for length in size)
    position = next((index for index, (kind, _) in enumerate(chunks) if kind == b"XMP "), len(chunks))
    chunks.insert(position, (b"EXIF", _riff_chunk(b"EXIF", exif.removeprefix(b"Exif\0\0"))))
    body = b"WEBP" + _riff_chunk(b"VP8X", extension) + b"".join(chunk for _, chunk in chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def embed_image_metadata(data, metadata, *, preserve_infotext=False):
    """Replace generation metadata while preserving the compressed image data."""
    with Image.open(io.BytesIO(data)) as image:
        kind, size = image.format, image.size
        if kind not in {"PNG", "JPEG", "WEBP"}:
            return data
        payload = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(payload) > MAX_METADATA:
            raise ValueError("Portable generation metadata exceeds the limit")
        if kind == "PNG":
            text = None if preserve_infotext and image.info.get("parameters") else _infotext(metadata, size)
            return _png_metadata(data, text, payload)
        exif = image.getexif()
        exif[PORTABLE_EXIF] = zlib.compress(payload)
        extra = exif.get_ifd(EXIF_IFD)
        if not preserve_infotext or not extra.get(USER_COMMENT):
            # The UserComment code prefix and BOM identify UTF-16 explicitly.
            extra[USER_COMMENT] = b"UNICODE\0\xfe\xff" + _infotext(metadata, size).encode("utf-16-be")
        if EXIF_IFD not in exif:
            exif[EXIF_IFD] = exif.get_ifd(EXIF_IFD)
        encoded = exif.tobytes()
        if kind == "JPEG":
            return _jpeg_metadata(data, encoded)
        return _webp_metadata(data, encoded, size, "A" in image.mode)


def read_image_metadata(image):
    """Read display-only details. Never treat file metadata as an execution graph."""
    try:
        raw = image.info.get(PORTABLE_KEY)
        if raw is None and image.format in {"JPEG", "WEBP"}:
            compressed = image.getexif().get(PORTABLE_EXIF)
            if isinstance(compressed, bytes) and len(compressed) <= MAX_METADATA:
                reader = zlib.decompressobj()
                raw = reader.decompress(compressed, MAX_METADATA + 1)
                if not reader.eof:
                    return None
        if not isinstance(raw, (str, bytes)) or len(raw) > MAX_METADATA:
            return None
        data = json.loads(raw)
    except (OSError, TypeError, ValueError, RecursionError, zlib.error):
        return None
    if not isinstance(data, dict) or data.get("version") != 1:
        return None
    generation = _public_generation(data.get("generation"))
    if generation is None:
        return None
    stages = _public_stages(data.get("inherited_stages"))
    if stages:
        generation["inherited"] = [_source_summary(row["summary"]) for row in reversed(stages[:-1]) if row["summary"]]
    created = data.get("created")
    job_id, index = data.get("job_id"), data.get("index")
    task = (f"{job_id}:{index}" if isinstance(job_id, str) and re.fullmatch(r"[0-9a-f]{32}", job_id)
            and type(index) is int and 1 <= index <= 1_000_000 else None)
    return {
        "generation": generation,
        "prompts": _public_prompts(data.get("prompts")),
        "created": created if type(created) in (int, float) and 0 < created < 4_102_444_800 else None,
        "original_task": task,
        "inherited_stages": stages,
    }


def _public_generation(saved):
    if not isinstance(saved, dict) or not isinstance(saved.get("workflow"), str) or not 0 < len(saved["workflow"]) <= 96:
        return None
    generation = {"workflow": saved["workflow"]}
    if isinstance(saved.get("seed"), str) and re.fullmatch(r"[0-9]{1,20}", saved["seed"]):
        generation["seed"] = saved["seed"]
    if isinstance(saved.get("workflow_config"), str) and len(saved["workflow_config"]) <= 64:
        generation["workflow_config"] = saved["workflow_config"]
    if isinstance(preset := saved.get("preset"), dict) and isinstance(preset.get("name"), str) and 0 < len(preset["name"]) <= 64:
        generation["preset"] = {"name": preset["name"]}
    for field, keys in (
        ("loras", ("name", "model", "clip", "sha256")),
        ("models", ("kind", "name", "node", "sha256", "primary")),
        ("samplers", ("node", "type", "steps", "sampler", "scheduler", "cfg", "denoise", "seed", "start_at_step",
                      "end_at_step", "add_noise")),
        ("task_features", ("id", "title")),
    ):
        rows = saved.get(field)
        if isinstance(rows, list):
            generation[field] = [_public_fields(row, keys) for row in rows[:128] if isinstance(row, dict)]
            if field == "loras":
                generation[field] = [row for row in generation[field] if _filename(row.get("name"))]
            if field == "task_features":
                generation[field] = [
                    {**_public_fields(row, keys), **({"control": _public_fields(row["control"], CONTROL_FIELDS)}
                                                    if isinstance(row.get("control"), dict) else {})}
                    for row in rows[:128] if isinstance(row, dict)
                ]
    if isinstance(inherited := saved.get("inherited"), list):
        generation["inherited"] = [_source_summary(source) for source in inherited[:8] if isinstance(source, dict)]
    return generation


def _public_prompts(prompts):
    return {
        role: [text[:32000] for text in prompts[role][:32] if isinstance(text, str)]
        for role in ("positive", "negative", "historical")
        if isinstance(prompts, dict) and isinstance(prompts.get(role), list)
    }


def _public_stages(stages):
    if not isinstance(stages, list):
        return []
    return [
        {
            "summary": _public_generation(row.get("summary")) or {},
            "prompts": _public_prompts(row.get("prompts")),
            "parameters": _node_parameters(row.get("parameters")),
        }
        for row in stages[:32] if isinstance(row, dict)
    ]


def _node_value(key, value):
    if type(value) in (int, bool) or type(value) is float and isfinite(value):
        return str(value) if type(value) is int and abs(value) > 2**53 - 1 else value
    if is_link(value) and NODE_ID.fullmatch(str(value[0])):
        return value
    if isinstance(value, dict) and re.fullmatch(r"lora_\d+", key):
        fields = ("on", "lora", "strength", "strengthTwo")
        return {field: cleaned for field in fields if (cleaned := _node_value(field, value.get(field))) is not None}
    if key in MODEL_FIELDS or re.fullmatch(r"lora(?:_name)?(?:_\d+)?|model_name|upscale_model", key):
        return _filename(value)
    if key in NODE_TEXT_FIELDS and isinstance(value, str) and re.fullmatch(r"[\w .()+-]{1,96}", value):
        return value
    if isinstance(value, str) and re.fullmatch(r"-?\d{1,20}", value):
        return value
    return None


def _node_parameters(parameters):
    if not isinstance(parameters, dict):
        return {}
    output, graph = parameters.get("output"), parameters.get("nodes")
    if not isinstance(output, str) or not NODE_ID.fullmatch(output) or not isinstance(graph, dict) or output not in graph:
        return {}
    nodes = {}
    for node_id in _ancestors(graph, output, cap=512):
        node = graph[node_id]
        if not NODE_ID.fullmatch(node_id) or not isinstance(node_type := node.get("class_type"), str) or len(node_type) > 128:
            continue
        inputs = {
            key: cleaned for key, value in node["inputs"].items()
            if isinstance(key, str) and 0 < len(key) <= 96 and not PRIVATE_INPUT.search(key)
            and (cleaned := _node_value(key, value)) is not None
        }
        nodes[node_id] = {"class_type": node_type, "inputs": inputs}
    return {"output": output, "nodes": nodes} if output in nodes else {}


def portable_inheritance(stages, workspace):
    rows, roots = [], {}
    for stage in stages:
        summary = stage["summary"]
        execution = stage.get("execution")
        trace = execution["trace"] if execution else {}
        graph, output = trace.get("prompt", {}), execution["output"] if execution else None
        features = trace.get("image_task_features")
        if summary.get("workflow") and execution:
            summary = image_metadata(
                graph, output, workflow=summary["workflow"], seed=summary.get("seed"), prompt_fields={},
                loras=summary.get("loras") or (), preset=summary.get("preset"), config=summary.get("workflow_config"),
                features=features.get(output, ()) if isinstance(features, dict) else (), workspace=workspace, roots=roots,
            )["generation"]
        prompts = stage.get("prompts") or legacy_generation_prompts(graph, output)
        rows.append({"summary": summary, "prompts": prompts,
                     "parameters": {"output": output, "nodes": graph}})
    return _public_stages(rows)


def _public_fields(row, keys):
    return {key: value for key in keys if (value := row.get(key)) is not None and (
        isinstance(value, str) and len(value) <= 512 or type(value) in (int, bool) or type(value) is float and isfinite(value)
    )}


def _source_summary(source):
    public = _public_fields(source, ("workflow", "workflow_config", "seed"))
    if isinstance(preset := source.get("preset"), dict):
        public["preset"] = _public_fields(preset, ("name",))
    if isinstance(loras := source.get("loras"), list):
        public["loras"] = [_public_fields(row, ("name", "model", "clip"))
                           for row in loras[:128] if isinstance(row, dict) and _filename(row.get("name"))]
    return public
