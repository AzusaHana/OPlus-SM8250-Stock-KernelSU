"""Model catalog: model codename -> device / OS variant, and kernel identity.

A "kernel key" hashes everything that changes the compiled Image: kernel
commit, vendor commit, stock config, the module-signing certificate and the
patches.  Two models with the same key produce the same Image and only differ
in which stock boot.img is packaged, so they are built once.
"""
import hashlib
import pathlib

from common import ROOT, load_json, sha256


def devices():
    return [load_json(path) for path in sorted((ROOT / "config" / "devices").glob("*.json"))]


def device(name):
    for item in devices():
        if item["id"] == name:
            return item
    raise SystemExit("Unknown device %r. Available: %s"
                     % (name, ", ".join(item["id"] for item in devices())))


def index():
    """model -> {device, device_id, os, variant, entry}."""
    table = {}
    for item in devices():
        for os_name, variant in item["variants"].items():
            for model, entry in variant["models"].items():
                table[model] = {"device": item, "device_id": item["id"], "os": os_name,
                                "variant": variant, "entry": entry}
    return table


def kernel_key(item, variant):
    """Identity of the compiled Image for one device/OS variant."""
    parts = [item["kernel"]["commit"], item["vendor"]["commit"],
             variant["config_sha256"]]
    parts += sorted(cert["der_sha256"] for cert in variant["trusted_module_certificates"])
    parts += ["%s=%s" % (name, sha256(ROOT / path))
              for name, path in sorted(item["patches"].items())]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def select(device_id="all", os_name="all", models=()):
    """Return the selected models as [{model, device_id, os, variant}]."""
    table = index()
    if models:
        unknown = [model for model in models if model not in table]
        if unknown:
            raise SystemExit("Unknown model(s) %s. Available: %s"
                             % (", ".join(unknown), ", ".join(sorted(table))))
        selected = list(models)
        for model in selected:
            item = table[model]
            if device_id != "all" and item["device_id"] != device_id:
                raise SystemExit("Model %s belongs to %s, not %s"
                                 % (model, item["device_id"], device_id))
            if os_name != "all" and item["os"] != os_name:
                raise SystemExit("Model %s is %s, not %s" % (model, item["os"], os_name))
    else:
        selected = sorted(model for model, item in table.items()
                          if (device_id == "all" or item["device_id"] == device_id)
                          and (os_name == "all" or item["os"] == os_name))
        if not selected:
            raise SystemExit("No model matches device=%s os=%s" % (device_id, os_name))
    return [{"model": model, "device_id": table[model]["device_id"],
             "os": table[model]["os"], "device": table[model]["device"],
             "variant": table[model]["variant"]} for model in selected]
