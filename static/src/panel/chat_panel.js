import { Component, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { SafeLoopChatWindow } from "../chat/chat_window";
import { SAFELOOP_ASK_EVENT, SAFELOOP_TOGGLE_EVENT } from "../systray/systray_item";

/** Panneau latéral disponible sur tous les écrans d'Odoo. */
export class SafeLoopChatPanel extends Component {
    static template = "safeloop_ai.ChatPanel";
    static components = { SafeLoopChatWindow };

    setup() {
        this.action = useService("action");
        this.state = proxy({ open: false, question: "", sessionKey: 1 });
        useBus(this.env.bus, SAFELOOP_TOGGLE_EVENT, () => {
            this.state.question = "";
            this.state.open = !this.state.open;
        });
        useBus(this.env.bus, SAFELOOP_ASK_EVENT, (ev) => {
            // Nouvelle fenêtre de conversation qui envoie la question dès son affichage.
            this.state.question = (ev.detail && ev.detail.question) || "";
            this.state.sessionKey++;
            this.state.open = true;
        });
        this.getPageContext = this.getPageContext.bind(this);
        this.close = () => {
            this.state.open = false;
        };
    }

    /** Ce que l'utilisateur regarde : envoyé à l'IA comme simple donnée de contexte. */
    getPageContext() {
        const controller = this.action.currentController;
        if (!controller) {
            return false;
        }
        const action = controller.action || {};
        const props = controller.props || {};
        return {
            ecran: action.name || action.display_name || false,
            modele: action.res_model || props.resModel || false,
            vue: controller.view?.type || props.type || false,
            id_enregistrement: props.resId || false,
        };
    }
}

registry.category("main_components").add("SafeLoopChatPanel", { Component: SafeLoopChatPanel });
