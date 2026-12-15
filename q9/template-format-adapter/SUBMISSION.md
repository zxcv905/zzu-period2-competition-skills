# Q9 提交说明（仅本地合成验证）

## 好任务

把内容移入模板不能只换一个主题色。真实科研排版要求 slide→layout→master 继承可查、placeholder idx/type/name 可复核、整册标题一致、图片不变形、页脚页码与主题存活，并能在真实软件里打开导出。这个 Skill 专门解决这些可检查的问题。

## 好作品

先解析实际 PPTX 并生成 `layout_map.json`，再按 Agent 的 `deck_spec.json` 克隆/编辑目标 slide 和 placeholder。默认标准库 OOXML 路径不依赖 python-pptx，原 master/layout/theme/footer 逐字节保留；新增图片使用原生关系及等比 contain，文本不启用 auto-fit，最多缩 4 pt 且不低于任务字号。模板缺失、槽位错误和溢出不会触发静默重建。

## 好效果

第二轮使用本地生成的真实 PPTX 母版/layout、两页合成 PDF 来源和 3:1 宽图，验证非默认主题继承、placeholder idx/type 回读、Evidence/Transition 备注、动态 output_contract、无 auto-fit、图片源字节与放置比例、真实 PDF/逐页 PNG 和字体嵌入。专项合成验收 15/15 通过；原共享回归 24 项中 23 项通过，唯一旧 test_15 仅因不接受当前包已有的 GITHUB_URL.txt 元数据而失败，排除该旧元数据预设的重复对照为 24/24。另测了缺模板、缺 task、错误证据/idx、溢出、渲染禁用、pdftocairo 降级、新鲜解包和基线完整性，并读取四页最终渲染图。

这里只记录本地合成能力证据，没有声称平台对照、分数、排名或正式 attempt。详细命令、逐项结果和真实限制见本轮 development_report.md。
