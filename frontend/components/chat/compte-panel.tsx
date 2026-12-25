"use client";

// SA-84 : connexion ou création de compte AU MILIEU de la conversation (sans quitter le chat).
// Après succès, ChatWindow lie la conversation en cours au compte (claim, SA-29).

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { type Compte, SessionError, connexion, inscription } from "@/lib/session";

type Mode = "connexion" | "inscription";

export function ComptePanel({
  raison,
  onConnecte,
  onFermer,
}: {
  raison: string;
  onConnecte: (compte: Compte) => Promise<void>;
  onFermer: () => void;
}) {
  const [mode, setMode] = useState<Mode>("inscription");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [nom, setNom] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);

  async function valider(event: React.FormEvent) {
    event.preventDefault();
    setErreur(null);
    if (mode === "inscription" && password.length < 12) {
      setErreur("Le mot de passe doit contenir au moins 12 caractères.");
      return;
    }
    setEnvoi(true);
    try {
      const compte =
        mode === "connexion" ? await connexion(email, password) : await inscription(email, password, nom);
      await onConnecte(compte);
    } catch (e) {
      if (e instanceof SessionError && e.status === 401) setErreur("Adresse e-mail ou mot de passe incorrect.");
      else if (e instanceof SessionError && e.status === 409) setErreur("Un compte existe déjà avec cette adresse : connectez-vous.");
      else setErreur(e instanceof Error ? e.message : "Une erreur est survenue. Réessayez.");
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <Card size="sm" className="border-sky-200 bg-sky-50/60">
      <CardHeader>
        <CardTitle>{mode === "inscription" ? "Créer un compte" : "Se connecter"}</CardTitle>
        <p className="text-sm text-muted-foreground">{raison}</p>
      </CardHeader>
      <CardContent>
        <form className="flex flex-col gap-2" onSubmit={valider}>
          {mode === "inscription" && (
            <Input
              value={nom}
              onChange={(e) => setNom(e.target.value)}
              placeholder="Nom complet (facultatif)"
              aria-label="Nom complet"
              maxLength={120}
              autoComplete="name"
            />
          )}
          <Input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Adresse e-mail"
            aria-label="Adresse e-mail"
            autoComplete="email"
          />
          <Input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={mode === "inscription" ? "Mot de passe (12 caractères minimum)" : "Mot de passe"}
            aria-label="Mot de passe"
            autoComplete={mode === "inscription" ? "new-password" : "current-password"}
          />
          {erreur && (
            <p role="alert" className="text-sm text-destructive">
              {erreur}
            </p>
          )}
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <Button type="submit" disabled={envoi} className="bg-sky-700 text-white hover:bg-sky-800">
              {envoi ? "Un instant…" : mode === "inscription" ? "Créer mon compte" : "Me connecter"}
            </Button>
            <Button type="button" variant="ghost" onClick={onFermer} disabled={envoi}>
              Plus tard
            </Button>
          </div>
          <button
            type="button"
            className="self-start text-xs text-sky-800 underline underline-offset-2"
            onClick={() => {
              setMode(mode === "inscription" ? "connexion" : "inscription");
              setErreur(null);
            }}
          >
            {mode === "inscription" ? "J'ai déjà un compte" : "Je n'ai pas encore de compte"}
          </button>
        </form>
      </CardContent>
    </Card>
  );
}
