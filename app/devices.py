"""Parser für die Antwort von getdevicelistinfos (AHA-HTTP-Interface der FRITZ!Box)."""
import xml.etree.ElementTree as ET


class Device:
    def __init__(self, is_group, attrs, name, fields, raw):
        self.is_group = is_group
        self.attrs = attrs      # Liste (Name, Wert) der Attribute von <device>/<group>
        self.name = name
        self.fields = fields    # Liste (Pfad, Text), z. B. ("hkr.tsoll", "44"); Attribute als "pfad@attr"
        self.raw = raw          # XML des Geräts (neu serialisiert, eingerückt)

    def attr(self, key, default=""):
        for k, v in self.attrs:
            if k == key:
                return v
        return default

    def get(self, path):
        for k, v in self.fields:
            if k == path:
                return v
        return None

    @property
    def ain(self):
        return self.attr("identifier")

    @property
    def product(self):
        p = self.attr("productname")
        if p:
            return p
        return "Gruppe" if self.is_group else "-"

    @property
    def present(self):
        return self.get("present") == "1"


def _walk(node, prefix, out):
    kids = list(node)
    for i, k in enumerate(kids):
        same = sum(1 for o in kids if o.tag == k.tag)
        seg = k.tag
        if same > 1:
            seg = f"{k.tag}[{sum(1 for o in kids[: i + 1] if o.tag == k.tag)}]"
        path = f"{prefix}.{seg}" if prefix else seg
        for a, v in k.attrib.items():
            out.append((f"{path}@{a}", v))
        if len(k):
            _walk(k, path, out)
        else:
            out.append((path, (k.text or "").strip()))


def parse_list(xml):
    try:
        root = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except ET.ParseError as e:
        raise ValueError(f"XML nicht lesbar: {e}") from e
    if root.tag != "devicelist":
        raise ValueError(f"Unerwartetes Wurzelelement <{root.tag}>")
    devices = []
    for node in root:
        if node.tag not in ("device", "group"):
            continue
        fields = []
        _walk(node, "", fields)
        name = next((v for k, v in fields if k == "name"), "")
        fields = [(k, v) for k, v in fields if k != "name"]
        copy = ET.fromstring(ET.tostring(node))
        ET.indent(copy)
        devices.append(
            Device(node.tag == "group", list(node.attrib.items()), name, fields,
                   ET.tostring(copy, encoding="unicode"))
        )
    return devices
