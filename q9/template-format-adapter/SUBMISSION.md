# Q9 提交说明（仅本地合成验证）

## 好任务

把内容移入模板不能只换一个主题色。真实科研排版要求 slide→layout→master 继承可查、placeholder idx/type/name 可复核、整册标题一致、图片不变形、页脚页码与主题存活，并能在真实软件里打开导出。这个 Skill 专门解决这些可检查的问题。

## 好作品

先解析实际 PPTX 并生成 `layout_map.json`，再按 Agent 的 `deck_spec.json` 克隆/编辑目标 slide 和 placeholder。默认标准库 OOXML 路径不依赖 python-pptx，原 master/layout/theme/footer 逐字节保留；新增图片使用原生关系及等比 contain，文本不启用 auto-fit，最多缩 4 pt 且不低于任务字号。模板缺失、槽位错误和溢出不会触发静默重建。

## 好效果

本地合成验证使用运行时生成的真实模板和宽图，验证非默认主题继承、标题位置/字号批量一致、placeholder 回读、备注、母版关系、图片源比例与放置比例一致、实际 PDF/逐页 PNG 和字体嵌入。还测试了无 sample slide 模板、错误 idx、缺图片/渲染器、独立解包和无 python-pptx 路径，并人工检查一页最终渲染图。

这里只记录本地合成能力证据，没有声称平台对照、分数、排名或正式 attempt。可复核条目及真实限制见 `bohrium/deck-engine/reports/local_validation.json`。
