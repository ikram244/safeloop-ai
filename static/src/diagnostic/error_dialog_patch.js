import { patch } from "@web/core/utils/patch";
import { ErrorDialog, WarningDialog } from "@web/core/errors/error_dialogs";
import { SAFELOOP_ASK_EVENT } from "../systray/systray_item";

/**
 * Phase 3 : bouton « Demander à SafeLoop AI » dans les fenêtres d'erreur.
 * Il ouvre le panneau de l'assistant avec l'erreur exacte ; l'écran courant
 * (modèle, enregistrement) est ajouté au contexte par le panneau.
 */
function buildQuestion(dialog, withTraceback) {
    const props = dialog.props || {};
    const title = dialog.title || props.title || props.name || "Erreur";
    let message = dialog.message || props.message || "";
    if (typeof message !== "string") {
        message = String(message);
    }
    const lines = [
        "Odoo m'affiche une erreur et je suis bloqué(e). Peux-tu m'aider à comprendre la cause et à la résoudre ?",
        "",
        `Titre de l'erreur : ${title}`,
        `Message : ${message.slice(0, 2000)}`,
    ];
    if (props.exceptionName) {
        lines.push(`Type technique : ${props.exceptionName}`);
    }
    if (props.model) {
        lines.push(`Modèle concerné : ${props.model}`);
    }
    const traceback = dialog.traceback || props.traceback;
    if (withTraceback && traceback) {
        lines.push("", "Fin de la trace technique :", String(traceback).slice(-800));
    }
    return lines.join("\n");
}

const askMethods = {
    askSafeLoop(withTraceback = false) {
        this.env.bus.trigger(SAFELOOP_ASK_EVENT, { question: buildQuestion(this, withTraceback) });
        if (this.props.close) {
            this.props.close();
        }
    },
};

patch(WarningDialog.prototype, askMethods);
patch(ErrorDialog.prototype, askMethods);
