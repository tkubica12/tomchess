import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, api } from "../api/client";
import type { CoachAnswer, Variant } from "../api/types";
import { IconSend } from "../app/icons";
import { figurine } from "../lib/chess";
import { czechSanToFigurine } from "../lib/coachText";
import { t, tCode } from "../i18n";
import { CoachProse, numberedFigurines, tMove, tMoves } from "./CoachProse";
import { Dots } from "./SummaryCard";

export interface AskContext {
  ply: number;
  moves: string[];
  /** "k pozici po 12. ♘f3" */
  label: string;
  /** The move part of the label ("12. ♘f3"); null at the starting position. */
  move: string | null;
}

interface Entry {
  id: number;
  question: string;
  context: AskContext;
  answer?: CoachAnswer;
  error?: string;
}

interface AskCardProps {
  gameId: string;
  context: AskContext;
  hidden: boolean;
  activeVariant: Variant | null;
  onJump: (context: AskContext) => void;
  onShowLine: (variant: Variant, answer: CoachAnswer, asked: AskContext) => void;
  /** Asks somewhere else than the game's coach route (the position of the day). */
  ask?: (context: AskContext, question: string) => Promise<CoachAnswer>;
}

const MAX = 400;

function ContextLabel({ context }: { context: AskContext }) {
  return <>{context.move === null ? context.label : tMove("ask.at", context.move)}</>;
}

/** Free questions about the position on the board; every answer stays pinned to its position. */
export function AskCard({ gameId, context, hidden, activeVariant, onJump, onShowLine, ask }: AskCardProps) {
  const [question, setQuestion] = useState("");
  const [thread, setThread] = useState<Entry[]>([]);
  const [busy, setBusy] = useState(false);
  const counter = useRef(0);

  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    const id = ++counter.current;
    const asked = { ...context, moves: [...context.moves] };
    setThread((items) => [...items, { id, question: text, context: asked }]);
    setQuestion("");
    setBusy(true);
    try {
      const answer = ask
        ? await ask(asked, text)
        : await api.ask(gameId, { ply: asked.ply, moves: asked.moves, question: text });
      setThread((items) => items.map((item) => (item.id === id ? { ...item, answer } : item)));
    } catch (err) {
      const message = tCode("error", err instanceof ApiError ? err.code : null, "error.generic");
      setThread((items) => items.map((item) => (item.id === id ? { ...item, error: message } : item)));
    } finally {
      setBusy(false);
    }
  };

  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send();
    }
  };

  if (hidden) return null;
  const last = thread[thread.length - 1];
  /** Above the input only when the next question is about another position than the last answer. */
  const moved = !last || last.context.ply !== context.ply || last.context.moves.join(" ") !== context.moves.join(" ");
  return (
    <section className="card rv-card rv-ask" aria-labelledby="rv-ask-title">
      <div className="card__head">
        <h2 id="rv-ask-title" className="card__title">
          {t("ask.title")}
        </h2>
      </div>
      {thread.length > 0 && (
        <ol className="rv-thread" aria-live="polite">
          {thread.map((item) => (
            <li key={item.id} className="rv-thread__item">
              <button type="button" className="rv-thread__at" onClick={() => onJump(item.context)}>
                <ContextLabel context={item.context} />
              </button>
              <p className="rv-thread__q">
                <span className="sr-only">{t("ask.you")}: </span>
                {item.question}
              </p>
              {item.answer ? (
                <div className="rv-thread__a">
                  {item.answer.checked && (item.answer.checked.legal || !item.answer.answer.text.trim()) && (
                    <p className={`rv-thread__checked${item.answer.checked.legal ? "" : " is-illegal"}`}>
                      {!item.answer.checked.legal
                        ? tMove("ask.illegal", czechSanToFigurine(item.answer.checked.text))
                        : item.answer.checked.after
                          ? tMoves("ask.checkedAfter", {
                              move: figurine(item.answer.checked.san),
                              after: numberedFigurines(item.answer.checked.after),
                            })
                          : tMove("ask.checked", figurine(item.answer.checked.san))}
                    </p>
                  )}
                  <CoachProse
                    text={item.answer.answer}
                    activeId={activeVariant && item.answer.answer.variants.includes(activeVariant) ? activeVariant.id : null}
                    onShow={item.answer.checked?.legal === false ? undefined : (variant) => item.answer && onShowLine(variant, item.answer, item.context)}
                  />
                </div>
              ) : item.error ? (
                <p className="rv-move__error" role="alert">
                  {item.error}
                </p>
              ) : (
                <p className="rv-wait" role="status">
                  <Dots />
                  {t("ask.sending")}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
      <form className="rv-ask__form" onSubmit={send}>
        <label className="sr-only" htmlFor="rv-ask-input">
          {t("ask.label")}
        </label>
        {moved && (
          <p className="rv-ask__at" aria-hidden="true">
            <ContextLabel context={context} />
          </p>
        )}
        <div className="rv-ask__row">
          <textarea
            id="rv-ask-input"
            className="input rv-ask__input"
            rows={2}
            maxLength={MAX}
            placeholder={t("ask.placeholder")}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKey}
          />
          <button type="submit" className="btn btn--primary btn--icon rv-ask__send" disabled={busy || !question.trim()} aria-label={t("ask.send")}>
            <IconSend />
          </button>
        </div>
      </form>
    </section>
  );
}
