"use client";

// Page Chat : dialogue avec l'assistant SmartCampus (SA-36 / SA-37).
// Chaque message passe par POST /api/v1/assistant/chat/{session_id} :
// le backend ajoute l'historique de la session et cumule le profil.
// SA-84 : on discute sans compte (session visiteur SA-25) ; on peut se connecter au milieu du
// dialogue sans le perdre (liaison SA-29) ; au retour, la conversation est reprise.

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ComptePanel } from "@/components/chat/compte-panel";
import { construireReponse } from "@/components/chat/replies";
import {
  AssistantError,
  INTENT_LABELS,
  type Intent,
  type Language,
  type LLMHealth,
  type Profil,
  type Understanding,
  getLLMHealth,
  sendChatMessage,
} from "@/lib/assistant";
import {
  type Compte,
  type MessageMemoire,
  SessionError,
  compteLocal,
  creerSessionVisiteur,
  deconnexion,
  historique,
  lierSession,
  mesSessions,
  sessionAccessible,
  sessionLocale,
  terminerSession,
} from "@/lib/session";

type ChatMessage =
  | { id: number; role: "user"; text: string; language: Language }
  | {
      id: number;
      role: "assistant";
      understanding: Understanding;
      profil: Profil;
      precedent: Profil | null;
      dejaIntroduits: Intent[];
      language: Language;
      historySent: number;
    }
  | { id: number; role: "error"; text: string }
  | { id: number; role: "info"; text: string };

type NewMessage = ChatMessage extends infer M ? (M extends ChatMessage ? Omit<M, "id"> : never) : never;

const LANGUAGES: { value: Language; label: string }[] = [
  { value: "fr", label: "Français" },
  { value: "en", label: "English" },
  { value: "arabizi", label: "Arabizi (tounsi)" },
];

const EXEMPLES: { text: string; language: Language }[] = [
  { text: "Nheb orientation fi IA, budget 4000 dt", language: "arabizi" },
  { text: "Je cherche une licence en informatique, pas en ligne", language: "fr" },
  { text: "I want to register in computer science online", language: "en" },
];

// Demandes qui demanderont un compte (préinscription, rendez-vous) : on propose de se connecter
const INTENTIONS_COMPTE: Intent[] = ["registration", "confirm", "reschedule", "cancel"];
const PROPOSER_APRES = 2; // réponses de l'assistant avant de proposer (une fois) de créer un compte

function cumuler(precedent: Profil | null, u: { intent: Intent; budget_dt: number | null; online: boolean | null }): Profil {
  return {
    intent: u.intent,
    budget_dt: u.budget_dt ?? precedent?.budget_dt ?? null,
    online: u.online ?? precedent?.online ?? null,
  };
}

/** Reprise : reconstruit les bulles à partir de la mémoire SA-26 (réponses enregistrées en JSON par SA-37). */
function reconstruire(memoire: MessageMemoire[], langue: Language) {
  const messages: NewMessage[] = [];
  let profil: Profil | null = null;
  const intents = new Set<Intent>();
  let vus = 0;
  for (const m of memoire) {
    if (m.role === "user") {
      messages.push({ role: "user", text: m.content, language: langue });
    } else if (m.role === "assistant") {
      let lu: { intent: Intent; budget_dt: number | null; online: boolean | null };
      try {
        lu = JSON.parse(m.content);
      } catch {
        continue;
      }
      const suivant = cumuler(profil, lu);
      messages.push({
        role: "assistant",
        understanding: {
          ...lu, normalized_message: "", language: langue, pipeline_version: "", model_id: "", mock: false,
        },
        profil: suivant,
        precedent: profil,
        dejaIntroduits: [...intents],
        language: langue,
        historySent: Math.max(0, vus - 1), // messages précédant la question de l'étudiant
      });
      intents.add(lu.intent);
      profil = suivant;
    }
    vus += 1;
  }
  return { messages, profil, intents };
}

function formatBudget(budget: number | null): string {
  return budget === null ? "non précisé" : `${budget.toLocaleString("fr-FR")} DT`;
}

function formatOnline(online: boolean | null): string {
  if (online === null) return "non précisé";
  return online ? "oui, en ligne" : "non, sur place";
}

function StatusBadge({ health }: { health: LLMHealth | null | undefined }) {
  if (health === undefined) {
    return <span className="text-xs text-muted-foreground">Vérification de l&apos;assistant…</span>;
  }
  if (!health?.reachable) {
    return (
      <span className="rounded-full bg-destructive/10 px-2.5 py-1 text-xs font-medium text-destructive">
        Assistant hors ligne
      </span>
    );
  }
  if (health.mock) {
    return (
      <span className="rounded-full bg-amber-100 px-2.5 py-1 text-xs font-medium text-amber-900">
        Mode test (mock)
      </span>
    );
  }
  return (
    <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-medium text-emerald-900">
      {health.model ?? "LLM"} en ligne
    </span>
  );
}

function Avatar({ label, className }: { label: string; className: string }) {
  return (
    <span
      aria-hidden
      className={`flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${className}`}
    >
      {label}
    </span>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <span className="rounded-full bg-background px-2 py-0.5 text-xs ring-1 ring-foreground/10">
      <span className="text-muted-foreground">{label} : </span>
      {value}
    </span>
  );
}

function AssistantBubble({
  understanding,
  profil,
  precedent,
  dejaIntroduits,
  language,
  historySent,
}: {
  understanding: Understanding;
  profil: Profil;
  precedent: Profil | null;
  dejaIntroduits: Intent[];
  language: Language;
  historySent: number;
}) {
  const [premiere, ...suite] = construireReponse(
    understanding.intent,
    profil,
    precedent,
    language,
    new Set(dejaIntroduits),
  );
  return (
    <div className="flex max-w-[85%] items-end gap-2">
      <Avatar label="SC" className="bg-sky-700 text-white" />
      <div className="rounded-2xl rounded-bl-sm bg-muted px-4 py-3 text-sm">
        <p>{premiere}</p>
        {suite.map((ligne) => (
          <p key={ligne} className="mt-1 font-medium">
            {ligne}
          </p>
        ))}
        {/* Profil cumulé de la conversation (SA-37), pas seulement le message actuel */}
        <div className="mt-3 flex flex-wrap gap-1.5">
          <Detail label="Intention" value={INTENT_LABELS[understanding.intent]} />
          <Detail label="Budget" value={formatBudget(profil.budget_dt)} />
          <Detail label="En ligne" value={formatOnline(profil.online)} />
        </div>
        <p className="mt-2 text-xs text-muted-foreground">
          {historySent > 0 ? `Contexte : ${historySent} message(s) précédent(s) envoyés au LLM` : "Premier message de la conversation"}
          {understanding.mock ? " · réponse factice (mode mock)" : ""}
        </p>
      </div>
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex items-end gap-2" aria-label="L'assistant analyse votre message">
      <Avatar label="SC" className="bg-sky-700 text-white" />
      <div className="flex gap-1 rounded-2xl rounded-bl-sm bg-muted px-4 py-3">
        {[0, 150, 300].map((delai) => (
          <span
            key={delai}
            className="size-1.5 animate-bounce rounded-full bg-muted-foreground"
            style={{ animationDelay: `${delai}ms` }}
          />
        ))}
      </div>
    </div>
  );
}

function ProfilCard({ profil }: { profil: Profil | null }) {
  const connus = profil ? [profil.intent, profil.budget_dt, profil.online].filter((v) => v !== null).length : 0;
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle>Profil du candidat</CardTitle>
        <div className="mt-1 flex items-center gap-2">
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
            <div className="h-full rounded-full bg-sky-700 transition-all" style={{ width: `${(connus / 3) * 100}%` }} />
          </div>
          <span className="text-xs text-muted-foreground">{connus} / 3</span>
        </div>
      </CardHeader>
      <CardContent>
        {profil ? (
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2 text-sm">
            <dt className="text-muted-foreground">Dernière demande</dt>
            <dd>{profil.intent ? INTENT_LABELS[profil.intent] : "—"}</dd>
            <dt className="text-muted-foreground">Budget</dt>
            <dd>{formatBudget(profil.budget_dt)}</dd>
            <dt className="text-muted-foreground">En ligne</dt>
            <dd>{formatOnline(profil.online)}</dd>
          </dl>
        ) : (
          <p className="text-sm text-muted-foreground">
            Le profil se remplit au fil de la conversation. Une information donnée une fois est conservée.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export function ChatWindow() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [language, setLanguage] = useState<Language>("fr");
  const [loading, setLoading] = useState(false);
  const [profil, setProfil] = useState<Profil | null>(null);
  const profilRef = useRef<Profil | null>(null); // profil avant le message en cours (réponses sans répétition)
  const intentsRef = useRef<Set<Intent>>(new Set()); // demandes déjà introduites dans la conversation
  const [health, setHealth] = useState<LLMHealth | null | undefined>(undefined);
  const sessionId = useRef<string | null>(null);
  const nextId = useRef(0);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  // SA-84
  const [compte, setCompte] = useState<Compte | null>(null);
  const compteRef = useRef<Compte | null>(null);
  const [panneau, setPanneau] = useState<string | null>(null); // raison affichée dans le panneau de connexion
  const dejaPropose = useRef(false);
  const reponses = useRef(0);
  const [reprise, setReprise] = useState(true);

  function majCompte(c: Compte | null) {
    compteRef.current = c;
    setCompte(c);
    compteLocal.ecrire(c);
  }

  function majSession(id: string | null) {
    sessionId.current = id;
    sessionLocale.ecrire(id);
  }

  async function restaurer(id: string): Promise<boolean> {
    const memoire = await historique(id, compteRef.current);
    if (memoire.length === 0) return false;
    const r = reconstruire(memoire, language);
    setMessages(r.messages.map((m) => ({ ...m, id: nextId.current++ }) as ChatMessage));
    profilRef.current = r.profil;
    intentsRef.current = r.intents;
    setProfil(r.profil);
    reponses.current = r.messages.filter((m) => m.role === "assistant").length;
    push({ role: "info", text: "Conversation reprise là où vous l'aviez laissée." });
    return true;
  }

  useEffect(() => {
    getLLMHealth().then(setHealth);
    // Reprise du dialogue : même navigateur (identifiant gardé) ou, connecté, dernière conversation du compte
    (async () => {
      const c = compteLocal.lire();
      majCompte(c);
      try {
        const id = sessionLocale.lire();
        if (id && (await sessionAccessible(id, c))) {
          sessionId.current = id;
          await restaurer(id);
          return;
        }
        majSession(null);
        if (c) {
          const [derniere] = await mesSessions(c);
          if (derniere) {
            majSession(derniere.session_id);
            await restaurer(derniere.session_id);
          }
        }
      } catch {
        // backend arrêté : on démarre une nouvelle conversation au premier message
      } finally {
        setReprise(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  function push(message: NewMessage) {
    setMessages((current) => [...current, { ...message, id: nextId.current++ } as ChatMessage]);
  }

  async function send(text: string, lang: Language) {
    const message = text.trim();
    if (!message || loading) return;
    push({ role: "user", text: message, language: lang });
    setInput("");
    setLoading(true);
    try {
      if (!sessionId.current) majSession(await creerSessionVisiteur());
      let reponse;
      try {
        reponse = await sendChatMessage(sessionId.current!, message, lang, compteRef.current?.token ?? null);
      } catch (erreur) {
        // session expirée, terminée ou plus accessible : on en ouvre une nouvelle et on renvoie le message
        if (!(erreur instanceof AssistantError) || ![401, 403, 404, 410].includes(erreur.status)) throw erreur;
        majSession(await creerSessionVisiteur());
        profilRef.current = null;
        intentsRef.current = new Set();
        push({ role: "info", text: "Votre ancienne session a expiré : une nouvelle conversation commence." });
        reponse = await sendChatMessage(sessionId.current!, message, lang, compteRef.current?.token ?? null);
      }
      push({
        role: "assistant",
        understanding: reponse.understanding,
        profil: reponse.profil,
        precedent: profilRef.current,
        dejaIntroduits: [...intentsRef.current],
        language: lang,
        historySent: reponse.history_sent,
      });
      profilRef.current = reponse.profil;
      intentsRef.current.add(reponse.understanding.intent);
      setProfil(reponse.profil);
      reponses.current += 1;
      // Connexion progressive : jamais obligatoire pour discuter, proposée au bon moment
      if (!compteRef.current && !dejaPropose.current) {
        if (INTENTIONS_COMPTE.includes(reponse.understanding.intent)) {
          dejaPropose.current = true;
          setPanneau("Pour une préinscription ou un rendez-vous, il vous faudra un compte. Votre conversation est gardée.");
        } else if (reponses.current >= PROPOSER_APRES) {
          dejaPropose.current = true;
          setPanneau("Créez un compte pour garder cette conversation et la reprendre plus tard, même sur un autre appareil.");
        }
      }
    } catch (error) {
      const texte =
        error instanceof AssistantError || error instanceof SessionError
          ? error.message
          : "Une erreur inattendue est survenue. Réessayez.";
      push({ role: "error", text: texte });
      if (error instanceof AssistantError && (error.status === 503 || error.status === 0)) {
        getLLMHealth().then(setHealth);
      }
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  function viderConversation() {
    majSession(null);
    profilRef.current = null;
    intentsRef.current = new Set();
    reponses.current = 0;
    setMessages([]);
    setProfil(null);
  }

  async function nouvelleConversation() {
    if (sessionId.current) await terminerSession(sessionId.current, compteRef.current);
    viderConversation();
  }

  /** Connexion au milieu du dialogue : la conversation en cours est rattachée au compte. */
  async function apresConnexion(c: Compte) {
    majCompte(c);
    setPanneau(null);
    if (!sessionId.current || messages.length === 0) {
      // rien en cours dans ce navigateur : on reprend la dernière conversation du compte
      const [derniere] = await mesSessions(c);
      if (derniere) {
        majSession(derniere.session_id);
        if (await restaurer(derniere.session_id)) return;
      }
      if (!sessionId.current) {
        push({ role: "info", text: `Connecté(e) : ${c.user.email}.` });
        return;
      }
    }
    try {
      await lierSession(sessionId.current, c);
      push({ role: "info", text: `Conversation enregistrée sur votre compte (${c.user.email}). Vous pourrez la reprendre plus tard.` });
    } catch (e) {
      if (e instanceof SessionError && e.status === 409) {
        viderConversation();
        push({ role: "info", text: "Cette conversation appartient à un autre compte : une nouvelle conversation commence." });
      } else if (e instanceof SessionError && e.status === 410) {
        viderConversation();
        push({ role: "info", text: "La conversation avait expiré : une nouvelle conversation commence." });
      } else {
        throw e;
      }
    }
  }

  async function seDeconnecter() {
    if (compteRef.current) await deconnexion(compteRef.current);
    majCompte(null);
    viderConversation(); // la conversation reste sur le compte ; ce navigateur repart en visiteur
    dejaPropose.current = false;
    push({ role: "info", text: "Vous êtes déconnecté(e). Votre conversation reste sur votre compte." });
  }

  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 p-4 md:p-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="flex size-10 items-center justify-center rounded-xl bg-sky-700 text-sm font-bold text-white">
            SC
          </span>
          <div>
            <h1 className="text-xl font-semibold tracking-tight">SmartCampus AI · Assistant d&apos;orientation</h1>
            <p className="text-sm text-muted-foreground">
              IIT · ISB · ISA · 2i2s — posez votre question en français, en anglais ou en tounsi (Arabizi).
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge health={health} />
          {compte ? (
            <>
              <span className="text-xs text-muted-foreground" title={compte.user.email}>
                {compte.user.full_name ?? compte.user.email}
              </span>
              <Button variant="ghost" onClick={seDeconnecter} disabled={loading}>
                Se déconnecter
              </Button>
            </>
          ) : (
            <Button
              variant="ghost"
              onClick={() => setPanneau("Connectez-vous pour garder cette conversation et la reprendre plus tard.")}
              disabled={loading}
            >
              Se connecter
            </Button>
          )}
          <Button variant="outline" onClick={nouvelleConversation} disabled={loading}>
            Nouvelle conversation
          </Button>
        </div>
      </header>

      <div className="grid flex-1 gap-6 md:grid-cols-[1fr_280px]">
        <Card className="h-[600px]">
          <CardContent className="flex min-h-0 flex-1 flex-col gap-4">
            <div className="flex flex-1 flex-col gap-3 overflow-y-auto" aria-live="polite">
              {reprise && <p className="m-auto text-sm text-muted-foreground">Recherche de votre conversation…</p>}
              {!reprise && messages.length === 0 && (
                <div className="flex flex-1 flex-col items-center justify-center gap-3 py-10 text-center">
                  <p className="text-sm text-muted-foreground">Essayez un exemple :</p>
                  <div className="flex flex-col gap-2">
                    {EXEMPLES.map((exemple) => (
                      <Button
                        key={exemple.text}
                        variant="secondary"
                        onClick={() => {
                          setLanguage(exemple.language);
                          send(exemple.text, exemple.language);
                        }}
                      >
                        {exemple.text}
                      </Button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((message) => {
                if (message.role === "user") {
                  return (
                    <div key={message.id} className="flex items-end justify-end gap-2">
                      <p className="max-w-[80%] rounded-2xl rounded-br-sm bg-sky-700 px-4 py-2 text-sm text-white">
                        {message.text}
                      </p>
                      <Avatar label="Vous" className="bg-muted text-[10px] text-muted-foreground" />
                    </div>
                  );
                }
                if (message.role === "assistant") {
                  return (
                    <div key={message.id} className="flex justify-start">
                      <AssistantBubble
                        understanding={message.understanding}
                        profil={message.profil}
                        precedent={message.precedent}
                        dejaIntroduits={message.dejaIntroduits}
                        language={message.language}
                        historySent={message.historySent}
                      />
                    </div>
                  );
                }
                if (message.role === "info") {
                  return (
                    <p key={message.id} className="mx-auto rounded-full bg-sky-50 px-3 py-1 text-center text-xs text-sky-900">
                      {message.text}
                    </p>
                  );
                }
                return (
                  <div key={message.id} className="flex justify-start">
                    <p role="alert" className="max-w-[85%] rounded-2xl rounded-bl-sm bg-destructive/10 px-4 py-2 text-sm text-destructive">
                      {message.text}
                    </p>
                  </div>
                );
              })}

              {loading && <TypingIndicator />}
              <div ref={bottomRef} />
            </div>

            <form
              className="flex flex-wrap gap-2 border-t pt-4"
              onSubmit={(event) => {
                event.preventDefault();
                send(input, language);
              }}
            >
              <label className="sr-only" htmlFor="langue">
                Langue
              </label>
              <select
                id="langue"
                value={language}
                onChange={(event) => setLanguage(event.target.value as Language)}
                className="h-8 rounded-lg border border-input bg-transparent px-2 text-sm"
              >
                {LANGUAGES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
              <Input
                ref={inputRef}
                autoFocus
                value={input}
                onChange={(event) => setInput(event.target.value)}
                placeholder="Écrivez votre message…"
                maxLength={600}
                aria-label="Votre message"
                className="flex-1"
              />
              <Button type="submit" disabled={loading || reprise || !input.trim()} className="bg-sky-700 text-white hover:bg-sky-800">
                Envoyer
              </Button>
            </form>
          </CardContent>
        </Card>

        <aside className="flex flex-col gap-4">
          {panneau && !compte && (
            <ComptePanel raison={panneau} onConnecte={apresConnexion} onFermer={() => setPanneau(null)} />
          )}
          <ProfilCard profil={profil} />
          <p className="text-xs text-muted-foreground">
            L&apos;assistant comprend votre demande (intention, budget, préférence en ligne). Les réponses
            détaillées sur les formations arriveront avec le RAG.
          </p>
        </aside>
      </div>
    </main>
  );
}
