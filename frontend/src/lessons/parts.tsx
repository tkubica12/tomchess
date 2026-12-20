import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Color, LessonCourseId, LessonDetail } from "../api/types";
import { parseCoachText } from "../lib/coachText";
import { paths } from "../lib/router";
import { t, tMaybe } from "../i18n";
import { tabStyle } from "../training/common";
import { SolveFrame } from "../training/SolveFrame";

/** A new attempt starts from a button below the board; on a phone that leaves the board above the screen. */
export function revealBoard(): void {
  window.requestAnimationFrame(() => {
    const board = document.querySelector(".solve__board");
    if (!board || board.getBoundingClientRect().top >= 0) return;
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    board.scrollIntoView({ block: "start", behavior: smooth ? "smooth" : "auto" });
  });
}

export const courseName = (course: LessonCourseId | string) => tMaybe(`lessons.course.${course}`, course);

/** Authored lesson text: moves written with Czech letters become figurine chips. */
export function LessonProse({ text, as: Tag = "span" }: { text: string; as?: "span" | "p" }) {
  return (
    <Tag>
      {parseCoachText(text).map((segment, i) =>
        segment.kind === "move" ? (
          <span key={i} className="san san--chip">
            {segment.san}
          </span>
        ) : (
          <span key={i}>{segment.text}</span>
        ),
      )}
    </Tag>
  );
}

/** White or black piece marker for a repertoire. */
export function SideMark({ side, labelled }: { side: Color; labelled?: boolean }) {
  const label = t(side === "white" ? "lessons.side.white" : "lessons.side.black");
  return (
    <span className={`ls-side ls-side--${side}`} title={label}>
      <span className="ls-side__piece" aria-hidden="true">
        {side === "white" ? "♔" : "♚"}
      </span>
      {labelled ? <span className="ls-side__text">{label}</span> : <span className="sr-only">{label}</span>}
    </span>
  );
}

/** A slim progress bar with its own label for screen readers. */
export function ProgressBar({ share, label }: { share: number; label: string }) {
  return (
    <span className="ls-bar" role="img" aria-label={label}>
      <span className="ls-bar__fill" style={{ transform: `scaleX(${Math.max(0, Math.min(1, share))})` }} />
    </span>
  );
}

/** The lesson's introduction, open on the first visit and folded afterwards. */
export function LessonIntro({ lesson, fold }: { lesson: LessonDetail; fold?: unknown }) {
  const key = `tomchess.lessonIntro.${lesson.id}`;
  const [open, setOpen] = useState(() => {
    try {
      return window.localStorage.getItem(key) === null;
    } catch {
      return true;
    }
  });
  // Once the player moves on (another step or mode), the intro folds away to free the screen.
  const firstFold = useRef(fold);
  useEffect(() => {
    if (fold !== firstFold.current) setOpen(false);
  }, [fold]);
  useEffect(() => {
    try {
      window.localStorage.setItem(key, "1");
    } catch {
      // Private mode: the intro simply opens every time.
    }
  }, [key]);
  if (lesson.intro.length === 0) return null;
  return (
    <details className="ls-intro" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="ls-intro__summary">{open ? t("lesson.intro.hide") : t("lesson.intro.show")}</summary>
      <div className="ls-intro__body">
        {lesson.intro.map((paragraph, i) => (
          <LessonProse key={i} as="p" text={paragraph} />
        ))}
      </div>
    </details>
  );
}

interface FrameProps {
  lesson: LessonDetail;
  board: ReactNode;
  /** Intro, stepper or mode switch: stays above whatever the step shows. */
  head?: ReactNode;
  /** The step's sentence repeated under the board on a phone. */
  caption?: ReactNode;
  children: ReactNode;
  busy?: boolean;
  className?: string;
}

/** The solve frame with the lesson's card beside the board. */
export function LessonFrame({ lesson, board, head, caption, children, busy, className = "" }: FrameProps) {
  return (
    <SolveFrame
      className={`solve--lesson ${className}`}
      pill={courseName(lesson.course)}
      meta={lesson.title}
      back={paths.lessons()}
      backLabel={t("lesson.back")}
      busy={busy}
      board={board}
      caption={caption}
      side={
        <section className="card rv-card solve__card ls-card" aria-labelledby="lesson-title">
          <span className="card__tab" style={tabStyle("train")}>
            {t("lessons.tab")}
          </span>
          <div className="solve__body ls-card__body">
            <h2 className="card__title ls-card__title" id="lesson-title">
              {lesson.side && <SideMark side={lesson.side} />}
              {lesson.title}
            </h2>
            {head}
            <div className="ls-panel" aria-live="polite">
              {children}
            </div>
          </div>
        </section>
      }
    />
  );
}
