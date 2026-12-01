// The set — the shared visual language of the redesign (docs/ui-rewrite/redesign-v2.md §1), derived from the takeoff
// canvas. Styles: styles/set.css (imported once in main.jsx). Gallery: /dev/set (pages/SetGallery.jsx).
export { default as TitleBlock } from "./TitleBlock.jsx";
export { default as SheetIndex } from "./SheetIndex.jsx";
export { default as Inspector, useNarrow } from "./Inspector.jsx";
export { default as Delta } from "./Delta.jsx";
export { default as RevisionCloud } from "./RevisionCloud.jsx";
export { default as Stamp } from "./Stamp.jsx";
export { default as DraftingGrid } from "./DraftingGrid.jsx";
export { default as SetEmpty, EMPTY_DRAWINGS } from "./SetEmpty.jsx";
export { DateCell, StageStrip, SheetThumb, ListFill } from "./ListParts.jsx";
export { default as StatusMark } from "./StatusMark.jsx";
export { default as SetupChecklist } from "./SetupChecklist.jsx";
export { default as SetSheet } from "./SetSheet.jsx";
export { default as PageFrame, FrameBar, BarButton, BarRule } from "./PageFrame.jsx";
export { GlassBar, GlassButton, GlassRule } from "./GlassBar.jsx";
export * from "./setModel.js";
