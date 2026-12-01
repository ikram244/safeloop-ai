import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { SafeLoopChatWindow } from "./chat_window";

/** Page complète : menu SafeLoop AI > Assistant. */
export class SafeLoopChatAction extends Component {
    static template = "safeloop_ai.ChatAction";
    static components = { SafeLoopChatWindow };
    props = useProps({ ...standardActionServiceProps });
}

registry.category("actions").add("safeloop_ai.chat", SafeLoopChatAction);
