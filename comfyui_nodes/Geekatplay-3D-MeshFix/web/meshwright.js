// Geekatplay Studio - Vladimir Chopine - geekatplay.com
// Shows the report on the nodes that have one to show, once they have run.
import { app } from "../../scripts/app.js";
import { ComfyWidgets } from "../../scripts/widgets.js";

const SHOWS_TEXT = ["MeshwrightTextDisplay", "MeshwrightPrintCheck", "MeshwrightSaveMesh", "MeshwrightAddFur", "MeshwrightSaveGLB", "MeshwrightSendToApp"];
const NAME = "meshwright_report";

app.registerExtension({
  name: "Geekatplay.Meshwright.Report",
  nodeCreated(node) {
    if (!SHOWS_TEXT.includes(node.comfyClass)) return;
    const onExecuted = node.onExecuted;
    node.onExecuted = function (output) {
      onExecuted?.apply(this, arguments);
      if (!output?.text) return;
      let widget = this.widgets?.find((w) => w.name === NAME);
      if (!widget) {
        widget = ComfyWidgets.STRING(this, NAME, ["STRING", { multiline: true }], app).widget;
        // Only for looking at: not saved with the workflow and not sent when it runs.
        widget.serialize = false;
        widget.options.serialize = false;
        if (widget.inputEl) widget.inputEl.readOnly = true;
        if (widget.element) widget.element.readOnly = true;
      }
      widget.value = output.text.join("\n").trimEnd();
      app.graph.setDirtyCanvas(true, true);
    };
  },
});
