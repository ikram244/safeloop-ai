import { Component, markup, onMounted, onPatched, onWillStart, proxy, signal, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { renderMarkdown } from "./markdown";

const MODEL = "safeloop.ai.conversation";

/**
 * Fenêtre de conversation SafeLoop AI, utilisée à la fois dans la page
 * complète (menu SafeLoop AI > Assistant) et dans le panneau latéral.
 */
export class SafeLoopChatWindow extends Component {
    static template = "safeloop_ai.ChatWindow";
    props = useProps({
        compact: t.boolean().optional(false),
        initialQuestion: t.string().optional(""),
        getPageContext: t.function().optional(),
        onClose: t.function().optional(),
    });

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.listRef = signal.ref();
        this.inputRef = signal.ref();
        this.state = proxy({
            conversations: [],
            activeId: false,
            activeName: "",
            messages: [],
            input: "",
            loading: false,
            showHistory: !this.props.compact,
            providers: [],
            providerId: false,
            defaultProviderId: false,
        });
        this.shouldScroll = true;
        this.suggestions = [
            _t("Que peux-tu faire pour moi ?"),
            _t("Quelles factures clients sont impayées ?"),
            _t("Quels produits sont en stock faible ?"),
        ];
        onWillStart(async () => {
            await this.loadProviders();
            await this.loadConversations(!this.props.initialQuestion);
        });
        onMounted(() => {
            this.scrollToBottom();
            if (this.props.initialQuestion) {
                this.newConversation();
                this.send(this.props.initialQuestion);
            }
        });
        onPatched(() => {
            if (this.shouldScroll) {
                this.scrollToBottom();
                this.shouldScroll = false;
            }
        });
    }

    // ------------------------------------------------------------------
    // Données
    // ------------------------------------------------------------------
    async loadProviders() {
        const data = await this.orm.call(MODEL, "get_providers", []);
        this.state.providers = data.providers;
        this.state.defaultProviderId = data.default_id;
        if (!this.state.providerId) {
            this.state.providerId = data.default_id;
        }
    }

    onProviderChange(ev) {
        this.state.providerId = parseInt(ev.target.value) || this.state.defaultProviderId;
    }

    get selectedProvider() {
        return this.state.providers.find((p) => p.id === this.state.providerId);
    }

    async loadConversations(openLatest = false) {
        this.state.conversations = await this.orm.call(MODEL, "get_conversations", []);
        if (openLatest && !this.state.activeId && this.state.conversations.length) {
            await this.openConversation(this.state.conversations[0]);
        }
    }

    async openConversation(conv) {
        this.state.activeId = conv.id;
        this.state.activeName = conv.name;
        // Chaque conversation garde le fournisseur avec lequel elle a été menée.
        if (conv.provider_id && this.state.providers.some((p) => p.id === conv.provider_id)) {
            this.state.providerId = conv.provider_id;
        } else {
            this.state.providerId = this.state.defaultProviderId;
        }
        this.state.messages = await this.orm.call(MODEL, "get_messages", [[conv.id]]);
        if (this.props.compact) {
            this.state.showHistory = false;
        }
        this.shouldScroll = true;
    }

    newConversation() {
        this.state.activeId = false;
        this.state.activeName = "";
        this.state.messages = [];
        this.state.input = "";
        this.state.providerId = this.state.defaultProviderId;
        if (this.props.compact) {
            this.state.showHistory = false;
        }
        this.focusInput();
    }

    async archiveConversation(conv) {
        await this.orm.call(MODEL, "archive_conversation", [[conv.id]]);
        if (conv.id === this.state.activeId) {
            this.newConversation();
        }
        await this.loadConversations();
    }

    async send(text) {
        const content = (text ?? this.state.input).trim();
        if (!content || this.state.loading) {
            return;
        }
        this.state.loading = true;
        this.state.input = "";
        // Affichage immédiat de la question en attendant la réponse.
        this.state.messages.push({ id: `tmp-${Date.now()}`, role: "user", content, sources: [], actions: [] });
        this.shouldScroll = true;
        try {
            if (!this.state.activeId) {
                this.state.activeId = await this.orm.call(MODEL, "create_conversation", []);
            }
            let pageContext = false;
            try {
                pageContext = this.props.getPageContext ? this.props.getPageContext() : false;
            } catch {
                pageContext = false;
            }
            const result = await this.orm.call(MODEL, "ask", [[this.state.activeId], content], {
                page_context: pageContext || false,
                provider_id: this.state.providerId || false,
            });
            this.state.messages.pop();
            this.state.messages.push(...result.messages);
            this.state.activeName = result.conversation.name;
            await this.loadConversations();
        } catch (error) {
            this.state.messages.pop();
            this.state.input = content;
            throw error; // affiché par la fenêtre d'erreur standard d'Odoo
        } finally {
            this.state.loading = false;
            this.shouldScroll = true;
            this.focusInput();
        }
    }

    // ------------------------------------------------------------------
    // Actions proposées (phase 6) : rien n'est exécuté sans ce clic.
    // ------------------------------------------------------------------
    async confirmAction(message, action) {
        const result = await this.orm.call("safeloop.ai.action", "action_confirm", [[action.id]]);
        this.replaceAction(message, result);
        if (result.state === "done") {
            this.notification.add(_t("%s : créé.", result.result_name || result.name), { type: "success" });
        } else if (result.state === "failed") {
            this.notification.add(result.error || _t("L'action a échoué."), { type: "danger" });
        }
    }

    async refuseAction(message, action) {
        const result = await this.orm.call("safeloop.ai.action", "action_refuse", [[action.id]]);
        this.replaceAction(message, result);
    }

    replaceAction(message, result) {
        const index = message.actions.findIndex((a) => a.id === result.id);
        if (index >= 0) {
            message.actions.splice(index, 1, result);
        }
    }

    openActionResult(action) {
        this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: action.result_model,
            res_id: action.result_id,
            views: [[false, "form"]],
            target: "current",
        });
        if (this.props.onClose) {
            this.props.onClose();
        }
    }

    actionStateLabel(state) {
        return {
            proposed: _t("En attente de votre confirmation"),
            done: _t("Exécutée"),
            refused: _t("Refusée"),
            failed: _t("Échec"),
        }[state] || state;
    }

    // ------------------------------------------------------------------
    // Interface
    // ------------------------------------------------------------------
    renderContent(message) {
        if (message.role === "assistant") {
            return markup(renderMarkdown(message.content));
        }
        return message.content;
    }

    onInput(ev) {
        this.state.input = ev.target.value;
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.send();
        }
    }

    toggleHistory() {
        this.state.showHistory = !this.state.showHistory;
    }

    focusInput() {
        const el = this.inputRef();
        if (el) {
            el.focus();
        }
    }

    scrollToBottom() {
        const el = this.listRef();
        if (el) {
            el.scrollTop = el.scrollHeight;
        }
    }
}
