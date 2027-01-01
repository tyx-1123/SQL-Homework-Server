"""Extract a rough table draft from a screenshot for teacher confirmation."""

from pathlib import Path


def extract_table(path: Path) -> dict:
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    detected, _ = engine(str(path))
    cells = []
    for box, text, confidence in detected or []:
        x = sum(point[0] for point in box) / len(box)
        y = sum(point[1] for point in box) / len(box)
        cells.append({"x": x, "y": y, "text": text, "confidence": round(float(confidence), 2)})
    cells.sort(key=lambda cell: cell["y"])
    if not cells:
        return {"columns": [], "rows": [], "warnings": ["未识别出文字，请手动填写预期结果"]}
    groups: list[list[dict]] = []
    for cell in cells:
        if groups and abs(cell["y"] - sum(item["y"] for item in groups[-1]) / len(groups[-1])) <= 14:
            groups[-1].append(cell)
        else:
            groups.append([cell])
    for group in groups:
        group.sort(key=lambda cell: cell["x"])
    headers = groups[0]
    if len(headers) < 2:
        return {"columns": [], "rows": [], "warnings": ["表头识别不完整，请手动填写预期结果"]}
    positions = [cell["x"] for cell in headers]
    rows = []
    for group in groups[1:]:
        row = [""] * len(headers)
        for cell in group:
            nearest = min(range(len(positions)), key=lambda index: abs(positions[index] - cell["x"]))
            row[nearest] = (row[nearest] + " " + cell["text"]).strip()
        rows.append(row)
    return {"columns": [cell["text"] for cell in headers], "rows": rows,
            "warnings": ["OCR 仅生成草稿；请逐格检查列名、数字和缺失单元格，再保存作业"]}
