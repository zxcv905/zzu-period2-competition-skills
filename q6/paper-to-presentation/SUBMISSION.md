# Q6 提交说明（仅本地合成验证）

## 好任务

论文不是逐段切页的素材堆。这个 Skill 把“问题—方法—结果—局限”的科研主线变成一页一个主张的可编辑演示，同时让每页的具体图、表、章节、页码与逐字引用可回查。它针对真实工作中的证据错位、备注复述、模板被替换、文字溢出和导出失真问题，不替 Agent 做论文结论。

## 好作品

Agent 先读真实论文/PDF/图和模板，再写 `deck_spec.json`；标准库 OOXML 内核据此生成或修改原生 PPTX，先出 `layout_map.json`，按 placeholder 写入并回读，保留 master/layout/theme/footer，写非重复讲者备注和过渡。LibreOffice 真导出 PDF，pdftoppm 生成逐页 PNG，并用 `pdfinfo/pdffonts/PNG` 解码和像素检查核验。无 python-pptx 的默认路径完整可用；异常输出带状态和原因的 `result.json`，不会把半成品标为完整。

## 好效果

本地合成覆盖论文主线正向例、真实 PDF 逐字证据回查、真实 PPTX 模板继承、原生文本/备注回读、实际 PDF/PNG 渲染、人工读一页渲染图，以及 quote 缺失、claim/notes 冲突、页数冲突、溢出、图片比例、缺渲染器和独立解包运行等反向/隔离测试。数值、方法或局限不因技术检查被自动判为科学正确。

这里只陈述本地可复核测试，不提供基础 Agent 对照、平台分数或正式 attempt。完整测试清单、测试数和环境限制见开发工作区 `bohrium/deck-engine/reports/local_validation.json`。
