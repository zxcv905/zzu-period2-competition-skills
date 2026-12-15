#!/usr/bin/env python3
"""Small, dependency-free OOXML presentation reader/editor/generator.

The editor copies every starting-deck part and changes only selected slide,
notes, media and presentation relationship parts.  Masters, layouts, themes,
footers and unselected slide XML are never rebuilt.  New slides are cloned from
an explicitly selected existing slide or created from a named/numbered layout.
"""
from __future__ import annotations

import copy
import hashlib
import io
import os
import posixpath
import re
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

from metrics import EMU_PER_INCH, contain_box, image_dimensions
from ooxml_base import BASE_FILES, NOTES_XML, NOTES_MASTER_XML, SLIDE_XML

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS = {"a": A, "p": P, "r": R, "pr": PR, "ct": CT}
REL_SLIDE = R + "/slide"
REL_LAYOUT = R + "/slideLayout"
REL_NOTES = R + "/notesSlide"
REL_NOTES_MASTER = R + "/notesMaster"
REL_IMAGE = R + "/image"
for prefix, uri in (("a", A), ("p", P), ("r", R)):
    ET.register_namespace(prefix, uri)


def q(namespace: str, tag: str) -> str:
    return f"{{{namespace}}}{tag}"


def xml_bytes(root: ET.Element) -> bytes:
    # LibreOffice is conservative about package-level parts: retain the
    # conventional default namespaces for Relationships and Content_Types
    # rather than emitting ns0 prefixes, while slide XML keeps a/p/r prefixes.
    root_namespace = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else ""
    if root_namespace in (PR, CT, "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"):
        ET.register_namespace("", root_namespace)
    return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(root, encoding="utf-8")


def parse_xml(data: bytes) -> ET.Element:
    return ET.fromstring(data)


def rels_part(part: str) -> str:
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", name + ".rels")


def resolve_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target))


def relative_target(source_part: str, target_part: str) -> str:
    return posixpath.relpath(target_part, posixpath.dirname(source_part))


def natural_key(name: str) -> list[Any]:
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rels_root(data: bytes | None = None) -> ET.Element:
    if data:
        return parse_xml(data)
    return ET.Element(q(PR, "Relationships"))


def add_relationship(root: ET.Element, rel_type: str, target: str, external: bool = False, rel_id: str | None = None) -> str:
    used = {item.get("Id") for item in root}
    if rel_id is None:
        number = 1
        while f"rId{number}" in used:
            number += 1
        rel_id = f"rId{number}"
    item = ET.SubElement(root, q(PR, "Relationship"), {"Id": rel_id, "Type": rel_type, "Target": target})
    if external:
        item.set("TargetMode", "External")
    return rel_id


def get_relationships(root: ET.Element, rel_type: str | None = None) -> list[ET.Element]:
    return [item for item in root if rel_type is None or item.get("Type") == rel_type]


def shape_placeholder(shape: ET.Element) -> dict[str, Any] | None:
    ph = shape.find("./p:nvSpPr/p:nvPr/p:ph", NS)
    if ph is None:
        ph = shape.find("./p:nvPicPr/p:nvPr/p:ph", NS)
    if ph is None:
        return None
    idx = ph.get("idx", "0")
    typ = ph.get("type", "body")
    return {"idx": int(idx) if str(idx).isdigit() else idx, "type": typ, "name": ""}


def shape_name(shape: ET.Element) -> str:
    node = shape.find("./p:nvSpPr/p:cNvPr", NS)
    if node is None:
        node = shape.find("./p:nvPicPr/p:cNvPr", NS)
    return node.get("name", "") if node is not None else ""


def placeholder_entries(root: ET.Element, part: str, origin: str) -> list[dict[str, Any]]:
    result = []
    for shape in root.findall("./p:cSld/p:spTree/p:sp", NS) + root.findall("./p:cSld/p:spTree/p:pic", NS):
        ph = shape_placeholder(shape)
        if ph is not None:
            ph.update({"name": shape_name(shape), "part": part, "origin": origin,
                       "geometry": direct_geometry(shape)})
            result.append(ph)
    return result


def direct_geometry(shape: ET.Element) -> dict[str, int] | None:
    xfrm = shape.find("./p:spPr/a:xfrm", NS)
    if xfrm is None:
        xfrm = shape.find("./p:xfrm", NS)
    if xfrm is None:
        return None
    off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
    if off is None or ext is None:
        return None
    try:
        return {"x": int(off.get("x", "0")), "y": int(off.get("y", "0")),
                "cx": int(ext.get("cx", "0")), "cy": int(ext.get("cy", "0"))}
    except ValueError:
        return None


def set_geometry(shape: ET.Element, geometry: dict[str, int]) -> None:
    sppr = shape.find("p:spPr", NS)
    if sppr is None:
        sppr = ET.SubElement(shape, q(P, "spPr"))
    xfrm = sppr.find("a:xfrm", NS)
    if xfrm is None:
        xfrm = ET.Element(q(A, "xfrm"))
        sppr.insert(0, xfrm)
    off = xfrm.find("a:off", NS)
    if off is None:
        off = ET.SubElement(xfrm, q(A, "off"))
    ext = xfrm.find("a:ext", NS)
    if ext is None:
        ext = ET.SubElement(xfrm, q(A, "ext"))
    for key in ("x", "y"):
        off.set(key, str(int(geometry[key])))
    for key in ("cx", "cy"):
        ext.set(key, str(int(geometry[key])))


def shape_text(shape: ET.Element) -> str:
    return "\n".join(node.text or "" for node in shape.findall(".//a:t", NS))


def notes_with_context(slide: dict[str, Any]) -> str:
    """Add concise evidence locators and delivery transition to native notes."""
    parts = [str(slide.get("notes", "")).strip()]
    evidence = list(slide.get("evidence", [])) if isinstance(slide.get("evidence", []), list) else []
    slots = slide.get("slots", {}) if isinstance(slide.get("slots", {}), dict) else {}
    for image in slots.get("images", []) if isinstance(slots.get("images", []), list) else []:
        if isinstance(image, dict) and isinstance(image.get("evidence"), list):
            evidence.extend(image["evidence"])
    locators = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        label = str(item.get("source", item.get("file", "source")))
        page = item.get("page", item.get("source_page"))
        if page not in (None, ""):
            label += " p." + str(page)
        for key in ("section", "figure", "table", "equation", "row", "field"):
            if item.get(key) not in (None, ""):
                label += " " + str(item[key])
        if label not in locators:
            locators.append(label)
    if locators:
        parts.append("Evidence: " + "; ".join(locators))
    transition = str(slide.get("transition", "")).strip()
    if transition:
        parts.append("Transition: " + transition)
    return "\n".join(part for part in parts if part)


def all_shapes(root: ET.Element) -> list[ET.Element]:
    tree = root.find("./p:cSld/p:spTree", NS)
    if tree is None:
        return []
    return [item for item in tree if item.tag in (q(P, "sp"), q(P, "pic"), q(P, "graphicFrame"), q(P, "grpSp"))]


def find_placeholder(root: ET.Element, semantic: str, idx: int | None = None) -> ET.Element | None:
    candidates = []
    for shape in all_shapes(root):
        ph = shape_placeholder(shape)
        if ph is None:
            continue
        if idx is not None:
            if str(ph["idx"]) == str(idx):
                candidates.append(shape)
            continue
        typ = ph["type"]
        if semantic == "title" and typ in ("title", "ctrTitle"):
            candidates.append(shape)
        elif semantic == "body" and typ in ("body", "obj", "subTitle"):
            candidates.append(shape)
        elif semantic not in ("title", "body") and typ == semantic:
            candidates.append(shape)
    if len(candidates) > 1 and idx is None:
        # Prefer an explicit body/title over subtitle/object ambiguity.
        preferred = {"title": ("title", "ctrTitle"), "body": ("body", "obj")}.get(semantic, ())
        candidates.sort(key=lambda item: preferred.index(shape_placeholder(item)["type"])
                        if shape_placeholder(item)["type"] in preferred else 99)
    return candidates[0] if candidates else None


def set_shape_text(shape: ET.Element, paragraphs: list[str], size_pt: float, bullet: bool = False) -> None:
    txbody = shape.find("p:txBody", NS)
    if txbody is None:
        txbody = ET.SubElement(shape, q(P, "txBody"))
        ET.SubElement(txbody, q(A, "bodyPr"))
        ET.SubElement(txbody, q(A, "lstStyle"))
    bodypr = txbody.find("a:bodyPr", NS)
    if bodypr is None:
        bodypr = ET.Element(q(A, "bodyPr"))
        txbody.insert(0, bodypr)
    # Explicit noAutofit: do not silently crush text in PowerPoint/LibreOffice.
    for tag in ("normAutofit", "spAutoFit"):
        for child in list(bodypr.findall(f"a:{tag}", NS)):
            bodypr.remove(child)
    if bodypr.find("a:noAutofit", NS) is None:
        bodypr.append(ET.Element(q(A, "noAutofit")))
    for paragraph in list(txbody.findall("a:p", NS)):
        txbody.remove(paragraph)
    for text in paragraphs or [""]:
        pnode = ET.SubElement(txbody, q(A, "p"))
        if bullet:
            ppr = ET.SubElement(pnode, q(A, "pPr"), {"marL": "228600", "indent": "-228600"})
            ET.SubElement(ppr, q(A, "buChar"), {"char": "•"})
        run = ET.SubElement(pnode, q(A, "r"))
        ET.SubElement(run, q(A, "rPr"), {"lang": "en-US", "sz": str(int(round(size_pt * 100))), "dirty": "0"})
        tnode = ET.SubElement(run, q(A, "t"))
        if str(text).startswith(" ") or str(text).endswith(" "):
            tnode.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        tnode.text = str(text)
        ET.SubElement(pnode, q(A, "endParaRPr"), {"lang": "en-US", "sz": str(int(round(size_pt * 100)))})


@dataclass
class SlideHandle:
    path: str
    rel_id: str
    source_index: int | None


class DeckPackage:
    def __init__(self, source: str | Path | None = None):
        self.source_path = Path(source).resolve() if source else None
        self.original_files: dict[str, bytes] = {}
        self.files: dict[str, bytes] = {}
        if self.source_path:
            if not self.source_path.is_file():
                raise FileNotFoundError(f"template/starting deck does not exist: {self.source_path}")
            with zipfile.ZipFile(self.source_path) as archive:
                bad = archive.testzip()
                if bad:
                    raise ValueError(f"corrupt starting PPTX member: {bad}")
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    self.files[info.filename] = archive.read(info.filename)
            self.original_files = dict(self.files)
            for required in ("[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"):
                if required not in self.files:
                    raise ValueError(f"not a presentation package; missing {required}")
        else:
            self.files = {name: text.encode("utf-8") for name, text in BASE_FILES.items()}
            self.original_files = dict(self.files)

    def root(self, part: str) -> ET.Element:
        return parse_xml(self.files[part])

    def set_root(self, part: str, root: ET.Element) -> None:
        self.files[part] = xml_bytes(root)

    def presentation_rels(self) -> ET.Element:
        return self.root("ppt/_rels/presentation.xml.rels")

    def _layout_for_slide(self, slide_part: str) -> str | None:
        rels_name = rels_part(slide_part)
        if rels_name not in self.files:
            return None
        for rel in get_relationships(self.root(rels_name), REL_LAYOUT):
            return resolve_target(slide_part, rel.get("Target", ""))
        return None

    def ordered_slides(self) -> list[SlideHandle]:
        pres = self.root("ppt/presentation.xml")
        rels = self.presentation_rels()
        relmap = {item.get("Id"): item for item in rels}
        result = []
        for slide_id in pres.findall("./p:sldIdLst/p:sldId", NS):
            rid = slide_id.get(q(R, "id"), "")
            rel = relmap.get(rid)
            if rel is not None:
                result.append(SlideHandle(resolve_target("ppt/presentation.xml", rel.get("Target", "")), rid, None))
        return result

    def _next_part_number(self, pattern: str) -> int:
        maximum = 0
        for name in self.files:
            match = re.fullmatch(pattern, name)
            if match:
                maximum = max(maximum, int(match.group(1)))
        return maximum + 1

    def _ensure_content_override(self, part: str, content_type: str) -> None:
        root = self.root("[Content_Types].xml")
        name = "/" + part
        for item in root.findall("ct:Override", NS):
            if item.get("PartName") == name:
                return
        ET.SubElement(root, q(CT, "Override"), {"PartName": name, "ContentType": content_type})
        self.set_root("[Content_Types].xml", root)

    def _ensure_notes_master(self) -> str:
        for name in self.files:
            if re.fullmatch(r"ppt/notesMasters/notesMaster\d+\.xml", name):
                return name
        number = self._next_part_number(r"ppt/notesMasters/notesMaster(\d+)\.xml")
        part = f"ppt/notesMasters/notesMaster{number}.xml"
        self.files[part] = NOTES_MASTER_XML.encode("utf-8")
        theme = next((name for name in sorted(self.files) if re.fullmatch(r"ppt/theme/theme\d+\.xml", name)), None)
        rels = rels_root()
        if theme:
            add_relationship(rels, R + "/theme", relative_target(part, theme))
        self.set_root(rels_part(part), rels)
        pres_rels = self.presentation_rels()
        rid = add_relationship(pres_rels, REL_NOTES_MASTER, relative_target("ppt/presentation.xml", part))
        self.set_root("ppt/_rels/presentation.xml.rels", pres_rels)
        pres = self.root("ppt/presentation.xml")
        lst = pres.find("p:notesMasterIdLst", NS)
        if lst is None:
            lst = ET.Element(q(P, "notesMasterIdLst"))
            master_lst = pres.find("p:sldMasterIdLst", NS)
            pres.insert(list(pres).index(master_lst) + 1 if master_lst is not None else 0, lst)
        ET.SubElement(lst, q(P, "notesMasterId"), {q(R, "id"): rid})
        self.set_root("ppt/presentation.xml", pres)
        self._ensure_content_override(part, "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml")
        return part

    def _new_notes(self, slide_part: str, text: str) -> str:
        number = self._next_part_number(r"ppt/notesSlides/notesSlide(\d+)\.xml")
        part = f"ppt/notesSlides/notesSlide{number}.xml"
        root = parse_xml(NOTES_XML.encode("utf-8"))
        body = find_placeholder(root, "body", 1) or find_placeholder(root, "body")
        if body is None:
            raise ValueError("internal notes skeleton has no body placeholder")
        set_shape_text(body, str(text).split("\n"), 12.0, bullet=False)
        self.set_root(part, root)
        master = self._ensure_notes_master()
        rels = rels_root()
        add_relationship(rels, REL_SLIDE, relative_target(part, slide_part))
        add_relationship(rels, REL_NOTES_MASTER, relative_target(part, master))
        self.set_root(rels_part(part), rels)
        self._ensure_content_override(part, "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml")
        return part

    def set_notes(self, slide_part: str, text: str) -> str:
        relname = rels_part(slide_part)
        rels = self.root(relname) if relname in self.files else rels_root()
        existing = get_relationships(rels, REL_NOTES)
        if existing:
            part = resolve_target(slide_part, existing[0].get("Target", ""))
            root = self.root(part)
            body = find_placeholder(root, "body", 1) or find_placeholder(root, "body")
            if body is None:
                # Notes pages without a body are structurally insufficient; do
                # not put speaker notes into an unrelated arbitrary shape.
                raise ValueError(f"notes slide has no body placeholder: {part}")
            set_shape_text(body, str(text).split("\n"), 12.0, bullet=False)
            self.set_root(part, root)
        else:
            part = self._new_notes(slide_part, text)
            add_relationship(rels, REL_NOTES, relative_target(slide_part, part))
            self.set_root(relname, rels)
        return part

    def notes_text(self, slide_part: str) -> str:
        relname = rels_part(slide_part)
        if relname not in self.files:
            return ""
        rels = self.root(relname)
        for rel in get_relationships(rels, REL_NOTES):
            part = resolve_target(slide_part, rel.get("Target", ""))
            if part in self.files:
                root = self.root(part)
                body = find_placeholder(root, "body", 1) or find_placeholder(root, "body")
                return shape_text(body) if body is not None else ""
        return ""

    def _clone_placeholder_from_layout(self, slide_root: ET.Element, slide_part: str, semantic: str, idx: int | None) -> ET.Element | None:
        layout = self._layout_for_slide(slide_part)
        if not layout or layout not in self.files:
            return None
        layout_root = self.root(layout)
        source_shape = find_placeholder(layout_root, semantic, idx)
        if source_shape is None:
            return None
        clone = copy.deepcopy(source_shape)
        # Layout text is a prompt, not slide content.  Remove it while retaining
        # style, geometry, placeholder identity and inherited theme relations.
        for paragraph in clone.findall(".//a:p", NS):
            for tnode in paragraph.findall(".//a:t", NS):
                tnode.text = ""
        tree = slide_root.find("./p:cSld/p:spTree", NS)
        if tree is None:
            return None
        # Avoid duplicate non-visual IDs.
        used = [int(n.get("id", "0")) for n in slide_root.findall(".//p:cNvPr", NS) if str(n.get("id", "0")).isdigit()]
        cnv = clone.find("./p:nvSpPr/p:cNvPr", NS)
        if cnv is not None:
            cnv.set("id", str(max(used or [1]) + 1))
        tree.append(clone)
        return clone

    def placeholder_geometry(self, slide_part: str, slide_root: ET.Element, shape: ET.Element) -> dict[str, int]:
        direct = direct_geometry(shape)
        if direct and direct["cx"] > 0 and direct["cy"] > 0:
            return direct
        ph = shape_placeholder(shape) or {}
        layout = self._layout_for_slide(slide_part)
        if layout and layout in self.files:
            layout_root = self.root(layout)
            candidate = find_placeholder(layout_root, str(ph.get("type", "body")), None)
            # Match idx exactly whenever possible.
            for shape_candidate in all_shapes(layout_root):
                layout_ph = shape_placeholder(shape_candidate)
                if layout_ph and str(layout_ph.get("idx")) == str(ph.get("idx")):
                    candidate = shape_candidate
                    break
            if candidate is not None:
                geom = direct_geometry(candidate)
                if geom:
                    return geom
            # PowerPoint layouts commonly omit xfrm and inherit geometry from
            # their master.  Resolve that relationship explicitly rather than
            # substituting a hard-coded blank-template box.
            layout_rels_name = rels_part(layout)
            if layout_rels_name in self.files:
                for rel in get_relationships(self.root(layout_rels_name), R + "/slideMaster"):
                    master = resolve_target(layout, rel.get("Target", ""))
                    if master not in self.files:
                        continue
                    master_root = self.root(master)
                    master_candidate = None
                    for shape_candidate in all_shapes(master_root):
                        master_ph = shape_placeholder(shape_candidate)
                        if master_ph and str(master_ph.get("idx")) == str(ph.get("idx")):
                            master_candidate = shape_candidate
                            break
                        if master_ph and master_candidate is None and master_ph.get("type") == ph.get("type"):
                            master_candidate = shape_candidate
                    if master_candidate is not None:
                        geom = direct_geometry(master_candidate)
                        if geom:
                            return geom
        raise ValueError(f"cannot resolve placeholder geometry in {slide_part}")

    def _clone_slide(self, source: SlideHandle) -> SlideHandle:
        number = self._next_part_number(r"ppt/slides/slide(\d+)\.xml")
        part = f"ppt/slides/slide{number}.xml"
        self.files[part] = self.files[source.path]
        old_rels = rels_part(source.path)
        rels = self.root(old_rels) if old_rels in self.files else rels_root()
        for notes_rel in list(get_relationships(rels, REL_NOTES)):
            rels.remove(notes_rel)
        self.set_root(rels_part(part), rels)
        pres_rels = self.presentation_rels()
        rid = add_relationship(pres_rels, REL_SLIDE, relative_target("ppt/presentation.xml", part))
        self.set_root("ppt/_rels/presentation.xml.rels", pres_rels)
        self._ensure_content_override(part, "application/vnd.openxmlformats-officedocument.presentationml.slide+xml")
        return SlideHandle(part, rid, None)

    def _layout_parts(self) -> list[str]:
        """Return layouts in presentation/master order, not filename guesswork."""
        ordered: list[str] = []
        pres = self.root("ppt/presentation.xml")
        pres_rels = {rel.get("Id"): rel for rel in self.presentation_rels()}
        master_ids = pres.findall("./p:sldMasterIdLst/p:sldMasterId", NS)
        for master_id in master_ids:
            rel = pres_rels.get(master_id.get(q(R, "id"), ""))
            if rel is None:
                continue
            master = resolve_target("ppt/presentation.xml", rel.get("Target", ""))
            if master not in self.files:
                continue
            master_rels_name = rels_part(master)
            master_rels = {item.get("Id"): item for item in self.root(master_rels_name)} if master_rels_name in self.files else {}
            for layout_id in self.root(master).findall("./p:sldLayoutIdLst/p:sldLayoutId", NS):
                layout_rel = master_rels.get(layout_id.get(q(R, "id"), ""))
                if layout_rel is None:
                    continue
                layout = resolve_target(master, layout_rel.get("Target", ""))
                if layout in self.files and layout not in ordered:
                    ordered.append(layout)
        # Preserve inspectability of valid but unreferenced template parts.
        for part in sorted((name for name in self.files if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", name)), key=natural_key):
            if part not in ordered:
                ordered.append(part)
        return ordered

    def _layout_part(self, selector: str | int | None) -> str:
        layouts = self._layout_parts()
        if not layouts:
            raise ValueError("template has no slide layout")
        if isinstance(selector, int) and not isinstance(selector, bool) or isinstance(selector, str) and selector.isdigit():
            index = int(selector)
            if 0 <= index < len(layouts):
                return layouts[index]
            raise IndexError(f"zero-based layout index out of range: {selector}")
        if selector:
            for part in layouts:
                csld = self.root(part).find("p:cSld", NS)
                if csld is not None and csld.get("name") == str(selector):
                    return part
            raise KeyError(f"layout name not found: {selector}")
        return layouts[0]

    def _new_slide_from_layout(self, selector: str | int | None) -> SlideHandle:
        layout = self._layout_part(selector)
        number = self._next_part_number(r"ppt/slides/slide(\d+)\.xml")
        part = f"ppt/slides/slide{number}.xml"
        root = parse_xml(SLIDE_XML.encode("utf-8"))
        self.files[part] = xml_bytes(root)
        rels = rels_root()
        add_relationship(rels, REL_LAYOUT, relative_target(part, layout))
        self.set_root(rels_part(part), rels)
        # Clone only placeholders.  Decorative layout/master objects remain
        # inherited instead of becoming flattened slide content.
        layout_root = self.root(layout)
        for shape in all_shapes(layout_root):
            if shape_placeholder(shape) is not None:
                ph = shape_placeholder(shape)
                self._clone_placeholder_from_layout(root, part, str(ph["type"]), int(ph["idx"]) if str(ph["idx"]).isdigit() else None)
        self.set_root(part, root)
        pres_rels = self.presentation_rels()
        rid = add_relationship(pres_rels, REL_SLIDE, relative_target("ppt/presentation.xml", part))
        self.set_root("ppt/_rels/presentation.xml.rels", pres_rels)
        self._ensure_content_override(part, "application/vnd.openxmlformats-officedocument.presentationml.slide+xml")
        return SlideHandle(part, rid, None)

    def build(self, spec: dict[str, Any], out_path: Path) -> dict[str, Any]:
        slides_spec = spec.get("slides", spec.get("outline", []))
        if not isinstance(slides_spec, list) or not slides_spec:
            raise ValueError("deck spec requires a non-empty slides list")
        mode = str(spec.get("mode") or ("edit" if spec.get("starting_deck") else "scratch"))
        original = self.ordered_slides()
        original_hashes = {handle.path: sha256(self.files[handle.path]) for handle in original}
        if not original and mode == "edit":
            raise ValueError("edit mode requires a starting deck with at least one slide")
        handles: list[SlideHandle] = []
        assignments: list[tuple[SlideHandle, dict[str, Any] | None, int]] = []
        change_log: list[dict[str, Any]] = []
        if mode == "edit":
            targeted: dict[int, dict[str, Any]] = {}
            for slide in slides_spec:
                target = slide.get("target_slide", slide.get("source_slide", slide.get("page")))
                if not isinstance(target, int) or not (1 <= target <= len(original)):
                    raise ValueError(f"edit target/source slide must be 1..{len(original)}: {target!r}")
                if target in targeted:
                    raise ValueError(f"duplicate edit target slide: {target}")
                targeted[target] = slide
            for index, handle in enumerate(original, 1):
                slide = targeted.get(index)
                handles.append(handle)
                assignments.append((handle, slide, index))
                if slide is None:
                    change_log.append({"file": handle.path, "slide": index, "change": "preserved unspecified slide byte-for-byte", "reason": "Q7 local edit scope"})
        else:
            for index, slide in enumerate(slides_spec, 1):
                source_index = slide.get("source_slide")
                if original:
                    if source_index is None:
                        source_index = 1
                    if not isinstance(source_index, int) or not (1 <= source_index <= len(original)):
                        raise ValueError(f"source_slide {source_index!r} outside 1..{len(original)}")
                    handle = self._clone_slide(original[source_index - 1])
                else:
                    handle = self._new_slide_from_layout(slide.get("layout"))
                handles.append(handle)
                assignments.append((handle, slide, index))
            # Only newly generated slides belong to the template output.  Old
            # sample slides remain as unreferenced original parts, never as
            # hidden substitutions for requested pages.
            pres = self.root("ppt/presentation.xml")
            slide_list = pres.find("p:sldIdLst", NS)
            if slide_list is None:
                slide_list = ET.Element(q(P, "sldIdLst"))
                master_list = pres.find("p:sldMasterIdLst", NS)
                pres.insert(list(pres).index(master_list) + 1 if master_list is not None else 0, slide_list)
            for child in list(slide_list):
                slide_list.remove(child)
            next_id = 256
            for handle in handles:
                ET.SubElement(slide_list, q(P, "sldId"), {"id": str(next_id), q(R, "id"): handle.rel_id})
                next_id += 1
            # Remove presentation relationships to old sample slides only.
            pres_rels = self.presentation_rels()
            current_rids = {handle.rel_id for handle in handles}
            for rel in list(get_relationships(pres_rels, REL_SLIDE)):
                if rel.get("Id") not in current_rids:
                    pres_rels.remove(rel)
            self.set_root("ppt/_rels/presentation.xml.rels", pres_rels)
            self.set_root("ppt/presentation.xml", pres)
        # Edit mode retains the existing presentation slide list exactly.
        fit_reports = []
        for handle, slide_spec, output_index in assignments:
            if slide_spec is None or slide_spec.get("action") == "preserve":
                continue
            report = self.apply_slide(handle, slide_spec, output_index, spec)
            fit_reports.extend(report.get("fit", []))
            change_log.extend(report.get("changes", []))
        # Refresh application counts as metadata only; content remains native XML.
        if "docProps/app.xml" in self.files:
            try:
                app = self.root("docProps/app.xml")
                # Extended-properties has a default namespace; use local names.
                for node in app.iter():
                    if node.tag.endswith("}Slides"):
                        node.text = str(len(handles))
                    if node.tag.endswith("}Notes"):
                        node.text = str(len(handles))
                self.set_root("docProps/app.xml", app)
            except ET.ParseError:
                pass
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(self.files):
                data = self.files[name]
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o600 << 16
                archive.writestr(info, data)
        retained = {}
        for prefix in ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/", "ppt/footers/"): 
            names = sorted(name for name in self.original_files if name.startswith(prefix) and not name.endswith("/"))
            retained[prefix] = {name: sha256(self.original_files[name]) == sha256(self.files.get(name, b"")) for name in names}
        preserved = {}
        if mode == "edit":
            specified_targets = {index for handle, slide, index in assignments if slide is not None and slide.get("action") != "preserve"}
            for index, handle in enumerate(original, 1):
                if index not in specified_targets:
                    preserved[str(index)] = original_hashes[handle.path] == sha256(self.files[handle.path])
        return {"slide_handles": handles, "assignments": assignments, "fit": fit_reports,
                "changes": change_log, "template_parts_retained": retained,
                "preserved_slide_xml": preserved, "mode": mode, "source_slide_count": len(original)}

    def apply_slide(self, handle: SlideHandle, slide: dict[str, Any], output_index: int, spec: dict[str, Any]) -> dict[str, Any]:
        root = self.root(handle.path)
        slots = slide.get("slots", {})
        if not isinstance(slots, dict):
            raise ValueError(f"slide {output_index}: slots must be an object")
        preserve_content = bool(slide.get("preserve_content"))
        constraints = spec.get("constraints", {}) if isinstance(spec.get("constraints"), dict) else {}
        global_min = float(constraints.get("min_font_pt", 12))
        defaults = spec.get("font_sizes", {}) if isinstance(spec.get("font_sizes"), dict) else {}
        font_rules = spec.get("format_rules", {}) if isinstance(spec.get("format_rules"), dict) else {}
        reports, changes, image_reports = [], [], []
        if not preserve_content:
            title = slots.get("title", slide.get("claim", ""))
            body = slots.get("body", [])
            if isinstance(body, str):
                body = [body]
            if not isinstance(body, list):
                raise ValueError(f"slide {output_index}: slots.body must be a string or list")
            body = [str(item) for item in body]
            claim = str(slide.get("claim", ""))
            if claim and claim not in str(title) and not any(claim in item for item in body):
                body.insert(0, claim)
            for semantic, value, bullet in (("title", str(title), False), ("body", [str(x) for x in body], True)):
                ph_map = slide.get("placeholders", {}) if isinstance(slide.get("placeholders"), dict) else {}
                raw_idx = ph_map.get(semantic, slots.get(semantic + "_placeholder_idx"))
                idx = int(raw_idx) if raw_idx not in (None, "") else None
                shape = find_placeholder(root, semantic, idx)
                if shape is None:
                    shape = self._clone_placeholder_from_layout(root, handle.path, semantic, idx)
                if shape is None:
                    raise ValueError(f"slide {output_index}: required {semantic} placeholder idx={idx} not found; no fallback blank template created")
                geometry = self.placeholder_geometry(handle.path, root, shape)
                rule = font_rules.get(semantic, {}) if isinstance(font_rules.get(semantic, {}), dict) else {}
                for key, source_key in (("x", "x_in"), ("y", "y_in"), ("cx", "width_in"), ("cy", "height_in")):
                    if source_key in rule:
                        geometry[key] = int(round(float(rule[source_key]) * EMU_PER_INCH))
                set_geometry(shape, geometry)
                from metrics import fit_text
                font_size = float(rule.get("font_size_pt", slots.get(semantic + "_font_size_pt", defaults.get(semantic, 28 if semantic == "title" else 20))))
                minimum = float(rule.get("minimum_font_size_pt", slots.get("minimum_" + semantic + "_font_size_pt", max(global_min, 16 if semantic == "title" else global_min))))
                font_path = spec.get("font_path")
                fit = fit_text([value] if semantic == "title" else list(value), geometry["cx"], geometry["cy"], font_size, minimum, font_path)
                fit.update({"slide": output_index, "placeholder": semantic, "idx": shape_placeholder(shape)["idx"]})
                reports.append(fit)
                set_shape_text(shape, [value] if semantic == "title" else list(value), fit["size_pt"], bullet=bullet)
                changes.append({"file": handle.path, "slide": output_index,
                                "change": f"wrote native {semantic} placeholder idx={shape_placeholder(shape)['idx']}; font={fit['size_pt']}pt",
                                "reason": str(slide.get("edit_reason", "deck_spec slots"))})
            for image in slots.get("images", []) if isinstance(slots.get("images", []), list) else []:
                image_reports.append(self._insert_image(root, handle, slide, image, output_index, spec))
            self.set_notes(handle.path, notes_with_context(slide))
        elif slide.get("notes"):
            self.set_notes(handle.path, notes_with_context(slide))
        self.set_root(handle.path, root)
        changes.extend({"file": handle.path, "slide": output_index, **image} for image in image_reports)
        return {"fit": reports, "changes": changes}

    def _insert_image(self, root: ET.Element, handle: SlideHandle, slide: dict[str, Any], image: dict[str, Any], output_index: int, spec: dict[str, Any]) -> dict[str, Any]:
        from caseio import resolve_input_path
        raw_path = image.get("path")
        if not raw_path:
            raise ValueError(f"slide {output_index}: image path required")
        spec_path = Path(spec["__spec_path"]) if spec.get("__spec_path") else None
        case_path = Path(spec["__case_path"]) if spec.get("__case_path") else None
        path = resolve_input_path(str(raw_path), spec_path, case_path)
        if not path.is_file():
            raise FileNotFoundError(f"slide {output_index}: image does not exist: {path}")
        width_px, height_px = image_dimensions(path)
        raw_idx = image.get("placeholder_idx")
        semantic = str(image.get("placeholder", "pic"))
        shape = find_placeholder(root, semantic, int(raw_idx) if raw_idx not in (None, "") else None)
        if shape is None:
            # A picture may target any exact idx, including pic placeholders.
            if raw_idx not in (None, ""):
                for candidate in all_shapes(root):
                    ph = shape_placeholder(candidate)
                    if ph and str(ph["idx"]) == str(raw_idx):
                        shape = candidate
                        break
        if shape is not None:
            geometry = self.placeholder_geometry(handle.path, root, shape)
        elif all(key in image for key in ("x_in", "y_in", "width_in", "height_in")):
            geometry = {key: int(round(float(image[source]) * EMU_PER_INCH)) for key, source in
                        (("x", "x_in"), ("y", "y_in"), ("cx", "width_in"), ("cy", "height_in"))}
        else:
            raise ValueError(f"slide {output_index}: image requires an existing placeholder or explicit x/y/width/height container")
        fitted = contain_box(width_px, height_px, geometry["cx"], geometry["cy"])
        media_number = self._next_part_number(r"ppt/media/image(\d+)\.[^.]+")
        ext = path.suffix.lower().lstrip(".") or "png"
        if ext == "jpg":
            content_ext = "jpeg"
        else:
            content_ext = ext
        media_part = f"ppt/media/image{media_number}.{content_ext}"
        self.files[media_part] = path.read_bytes()
        ct = self.root("[Content_Types].xml")
        defaults = {item.get("Extension", "").lower() for item in ct.findall("ct:Default", NS)}
        if content_ext not in defaults:
            mime = "image/jpeg" if content_ext == "jpeg" else f"image/{content_ext}"
            ET.SubElement(ct, q(CT, "Default"), {"Extension": content_ext, "ContentType": mime})
            self.set_root("[Content_Types].xml", ct)
        relname = rels_part(handle.path)
        rels = self.root(relname) if relname in self.files else rels_root()
        rid = add_relationship(rels, REL_IMAGE, relative_target(handle.path, media_part))
        self.set_root(relname, rels)
        tree = root.find("./p:cSld/p:spTree", NS)
        if tree is None:
            raise ValueError("slide shape tree missing")
        used = [int(n.get("id", "0")) for n in root.findall(".//p:cNvPr", NS) if str(n.get("id", "0")).isdigit()]
        shape_id = max(used or [1]) + 1
        pic = ET.Element(q(P, "pic"))
        nv = ET.SubElement(pic, q(P, "nvPicPr"))
        ET.SubElement(nv, q(P, "cNvPr"), {"id": str(shape_id), "name": str(image.get("name") or f"Evidence Image {shape_id}"), "descr": str(image.get("alt", ""))})
        ET.SubElement(nv, q(P, "cNvPicPr"))
        nvpr = ET.SubElement(nv, q(P, "nvPr"))
        if shape is not None:
            ph = shape_placeholder(shape)
            if ph:
                ET.SubElement(nvpr, q(P, "ph"), {"type": str(ph["type"]), "idx": str(ph["idx"])})
        blipfill = ET.SubElement(pic, q(P, "blipFill"))
        ET.SubElement(blipfill, q(A, "blip"), {q(R, "embed"): rid})
        stretch = ET.SubElement(blipfill, q(A, "stretch"))
        ET.SubElement(stretch, q(A, "fillRect"))
        sppr = ET.SubElement(pic, q(P, "spPr"))
        xfrm = ET.SubElement(sppr, q(A, "xfrm"))
        ET.SubElement(xfrm, q(A, "off"), {"x": str(geometry["x"] + fitted["x_offset_emu"]), "y": str(geometry["y"] + fitted["y_offset_emu"])})
        ET.SubElement(xfrm, q(A, "ext"), {"cx": str(fitted["width_emu"]), "cy": str(fitted["height_emu"])})
        geom = ET.SubElement(sppr, q(A, "prstGeom"), {"prst": "rect"})
        ET.SubElement(geom, q(A, "avLst"))
        tree.append(pic)
        return {"change": "inserted native image with aspect-preserving contain", "reason": f"source image {path.name}",
                "image": str(path), "media_part": media_part, "embed": rid,
                "source_sha256": sha256(path.read_bytes()), "source_width": width_px, "source_height": height_px,
                "source_ratio": fitted["source_ratio"], "placed_ratio": fitted["placed_ratio"],
                "container_x": geometry["x"], "container_y": geometry["y"],
                "container_cx": geometry["cx"], "container_cy": geometry["cy"],
                "x": geometry["x"] + fitted["x_offset_emu"], "y": geometry["y"] + fitted["y_offset_emu"],
                "cx": fitted["width_emu"], "cy": fitted["height_emu"]}

    def layout_map(self) -> dict[str, Any]:
        pres = self.root("ppt/presentation.xml")
        size = pres.find("p:sldSz", NS)
        masters = {}
        for part in sorted((n for n in self.files if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n)), key=natural_key):
            root = self.root(part)
            masters[part] = {"name": (root.find("p:cSld", NS).get("name", "") if root.find("p:cSld", NS) is not None else ""),
                             "placeholders": placeholder_entries(root, part, "master"), "layouts": [], "theme": None}
            relname = rels_part(part)
            if relname in self.files:
                for rel in self.root(relname):
                    if rel.get("Type") == REL_LAYOUT:
                        masters[part]["layouts"].append(resolve_target(part, rel.get("Target", "")))
                    if rel.get("Type") == R + "/theme":
                        masters[part]["theme"] = resolve_target(part, rel.get("Target", ""))
        layouts = {}
        ordered_layouts = self._layout_parts()
        for layout_index, part in enumerate(ordered_layouts):
            root = self.root(part)
            csld = root.find("p:cSld", NS)
            master = None
            relname = rels_part(part)
            if relname in self.files:
                for rel in get_relationships(self.root(relname), R + "/slideMaster"):
                    master = resolve_target(part, rel.get("Target", ""))
            layouts[part] = {"name": csld.get("name", "") if csld is not None else "", "type": root.get("type", ""),
                             "index": layout_index, "number": layout_index + 1,
                             "master": master, "placeholders": placeholder_entries(root, part, "layout")}
        themes = {}
        for part in sorted(n for n in self.files if re.fullmatch(r"ppt/theme/theme\d+\.xml", n)):
            root = self.root(part)
            scheme = root.find(".//a:fontScheme", NS)
            themes[part] = {"name": root.get("name", ""), "font_scheme": scheme.get("name", "") if scheme is not None else "",
                            "major_latin": (root.find(".//a:majorFont/a:latin", NS).get("typeface", "") if root.find(".//a:majorFont/a:latin", NS) is not None else ""),
                            "minor_latin": (root.find(".//a:minorFont/a:latin", NS).get("typeface", "") if root.find(".//a:minorFont/a:latin", NS) is not None else ""),
                            "theme_sha256": sha256(self.files[part])}
        return {"slide_size": {"cx": int(size.get("cx", "0")), "cy": int(size.get("cy", "0"))} if size is not None else {},
                "masters": masters, "layouts": layouts, "themes": themes,
                "slides": self.inspect()["slides"]}

    def inspect(self) -> dict[str, Any]:
        report: dict[str, Any] = {"zip_readable": False, "xml_errors": [], "relationship_errors": [], "slides": []}
        # Validate all XML/rels parts and internal relationship targets.
        for name, data in self.files.items():
            if name.endswith((".xml", ".rels")) or name == "[Content_Types].xml":
                try:
                    parse_xml(data)
                except ET.ParseError as exc:
                    report["xml_errors"].append(f"{name}: {exc}")
        for name in [n for n in self.files if n.endswith(".rels")]:
            if name == "_rels/.rels":
                source = ""
            else:
                directory, filename = posixpath.split(name)
                source = posixpath.join(posixpath.dirname(directory), filename[:-5])
            try:
                rels = self.root(name)
            except KeyError:
                continue
            for rel in rels:
                if rel.get("TargetMode") == "External":
                    continue
                target = resolve_target(source, rel.get("Target", "")) if source else rel.get("Target", "").lstrip("/")
                if target not in self.files:
                    report["relationship_errors"].append(f"{name}:{rel.get('Id')} -> {target} missing")
        handles = self.ordered_slides()
        report["slide_count"] = len(handles)
        for index, handle in enumerate(handles, 1):
            root = self.root(handle.path)
            native_shapes = [shape for shape in all_shapes(root) if shape_text(shape)]
            layout = self._layout_for_slide(handle.path)
            layout_name = ""
            if layout and layout in self.files:
                csld = self.root(layout).find("p:cSld", NS)
                layout_name = csld.get("name", "") if csld is not None else ""
            images = []
            for pic in root.findall("./p:cSld/p:spTree/p:pic", NS):
                geom = direct_geometry(pic)
                blip = pic.find("./p:blipFill/a:blip", NS)
                images.append({"name": shape_name(pic), "geometry": geom, "embed": blip.get(q(R, "embed")) if blip is not None else None})
            report["slides"].append({
                "slide": index, "part": handle.path, "text": "\n".join(shape_text(s) for s in native_shapes),
                "native_text_shapes": len(native_shapes), "native_text": [shape_text(s) for s in native_shapes],
                "notes": self.notes_text(handle.path), "layout_part": layout, "layout_name": layout_name,
                "placeholders": [dict(shape_placeholder(s), name=shape_name(s), geometry=direct_geometry(s))
                                 for s in all_shapes(root) if shape_placeholder(s)], "images": images,
            })
        report["zip_readable"] = not report["xml_errors"]
        return report

    def save_copy(self, path: Path) -> None:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in self.files.items():
                archive.writestr(name, data)


def read_pptx(path: Path) -> DeckPackage:
    return DeckPackage(path)
