# Expected behavior — SYNTHETIC Q3 only

With the documented local render/font tools, the command exits 0 and returns `case_status: complete`. Real SVG/PDF/PNG contain Chinese text and the layers `regions/nodes/edges/labels/legend`; entities, edges and legend encoding are also emitted.

Mechanical expectations: four compartment regions; six explicitly typed biological nodes; five source-bound edges; bind/activation/modify/transport have distinct endpoints/styles; cross-compartment flags match parent regions; activation/modify/transport are directed. Every source quote and hash validates.

Read the actual figure.png: the ligand is extracellular, receptor on the membrane band, kinase and cytoplasmic TF in cytoplasm, nuclear TF and target gene in nucleus; the orthogonal transport route travels into the nucleus without crossing another node. These are layout expectations for an invented test graph, not assertions about real biology.

Changing an entity to an undeclared type, making activation bidirectional, omitting a cross-region flag or violating containment must block `complete` with Q3-specific issue codes. Missing spec/task is blocked; missing renderer/font/font-inspection tools yields honest review status. No hidden or official materials are used and no benchmark score is asserted.
