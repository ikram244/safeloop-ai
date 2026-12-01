import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";

export const SAFELOOP_TOGGLE_EVENT = "SAFELOOP_AI:TOGGLE_PANEL";
/** Ouvre le panneau et pose directement une question (utilisé par le diagnostic). */
export const SAFELOOP_ASK_EVENT = "SAFELOOP_AI:ASK";

/** Icône SafeLoop AI dans la barre du haut : ouvre ou ferme le panneau latéral. */
export class SafeLoopSystray extends Component {
    static template = "safeloop_ai.Systray";

    toggle() {
        this.env.bus.trigger(SAFELOOP_TOGGLE_EVENT);
    }
}

registry.category("systray").add("safeloop_ai.systray", { Component: SafeLoopSystray }, { sequence: 30 });
