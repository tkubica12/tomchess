import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { LessonCourse, LessonSummary, LessonsResponse } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { errorText, tabStyle } from "../training/common";
import { courseProgress, lessonShare, lessonState, nextLesson } from "./model";
import { ProgressBar, SideMark } from "./parts";

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; value: LessonsResponse };

const COURSE_TAB: Record<string, string> = { openings: "play", mates: "games", endgames: "profile" };

/** Lessons overview: one shelf per course. */
export function LessonsScreen() {
  const [load, setLoad] = useState<Load>({ kind: "loading" });

  const fetch = useCallback(() => {
    let cancelled = false;
    api.lessons().then(
      (value) => !cancelled && setLoad({ kind: "ready", value }),
      (error) => !cancelled && setLoad({ kind: "error", message: errorText(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => fetch(), [fetch]);

  const courses = load.kind === "ready" ? load.value.courses.filter((c) => c.lessons.length > 0) : [];
  const next = load.kind === "ready" ? nextLesson(load.value.courses) : null;

  return (
    <main className="page lessons">
      <div className="page__head">
        <a className="lessons__crumb" {...linkProps(paths.training())}>
          {t("nav.training")}
        </a>
        <h1 className="page__title">{t("lessons.title")}</h1>
        <p className="page__lead">{t("lessons.lead")}</p>
      </div>

      {load.kind === "loading" && <div className="rows rows--loading" aria-busy="true" aria-label={t("lessons.loading")} />}
      {load.kind === "error" && (
        <div className="training__error">
          <p className="notice notice--error" role="alert">
            {t("lessons.loadError")} {load.message}
          </p>
          <button
            type="button"
            className="btn btn--quiet"
            onClick={() => {
              setLoad({ kind: "loading" });
              fetch();
            }}
          >
            {t("training.retry")}
          </button>
        </div>
      )}
      {load.kind === "ready" && courses.length === 0 && <p className="pf-note lessons__empty">{t("lessons.empty")}</p>}

      {courses.length > 0 && (
        <div className="lessons__courses">
          {courses.map((course) => (
            <CourseShelf key={course.id} course={course} nextId={next?.id ?? null} />
          ))}
        </div>
      )}
    </main>
  );
}

function CourseShelf({ course, nextId }: { course: LessonCourse; nextId: string | null }) {
  const { done, total } = courseProgress(course);
  return (
    <section className={`card ls-course ls-course--${course.id}`} aria-labelledby={`course-${course.id}`}>
      <span className="card__tab" style={tabStyle(COURSE_TAB[course.id] ?? "train")}>
        {t("lessons.courseTab", { done, total })}
      </span>
      <div className="card__head ls-course__head">
        <h2 className="card__title" id={`course-${course.id}`}>
          {course.title}
        </h2>
        <p className="pf-note ls-course__summary">{course.summary}</p>
      </div>
      <ul className="ls-shelf">
        {course.lessons.map((lesson) => (
          <li key={lesson.id}>
            <LessonTile lesson={lesson} next={lesson.id === nextId} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function LessonTile({ lesson, next }: { lesson: LessonSummary; next: boolean }) {
  const state = lessonState(lesson);
  const share = lessonShare(lesson);
  const count = lesson.decisions && !lesson.complete
    ? t("lesson.chapter.count", { seen: lesson.studied ?? 0, known: lesson.mastered ?? 0, n: lesson.decisions })
    : t(lesson.kind === "repertoire" ? "lessons.count.lines" : "lessons.count.steps", { done: lesson.done, total: lesson.total });
  return (
    <a className={`ls-tile is-${state}${next ? " is-next" : ""}`} {...linkProps(paths.lesson(lesson.id))}>
      <span className="ls-tile__top">
        {lesson.side && <SideMark side={lesson.side} />}
        <span className="ls-tile__title">{lesson.title}</span>
        {state === "complete" ? (
          <span className="stamp stamp--win ls-tile__stamp">{t("lessons.state.complete")}</span>
        ) : (
          next && <span className="ls-tile__next">{state === "started" ? t("lessons.continue") : t("lessons.start")}</span>
        )}
      </span>
      <span className="ls-tile__summary">{lesson.summary}</span>
      <span className="ls-tile__progress">
        <ProgressBar share={share} label={count} />
        <span className="ls-tile__count" aria-hidden="true">
          {count}
        </span>
      </span>
    </a>
  );
}
