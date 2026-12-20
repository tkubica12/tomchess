import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { LessonCourse } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { tabStyle } from "../training/common";
import { courseProgress, lessonShare, lessonState, nextLesson } from "./model";
import { ProgressBar, SideMark } from "./parts";

function useCourses(): LessonCourse[] | null {
  const [courses, setCourses] = useState<LessonCourse[] | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.lessons().then(
      (res) => !cancelled && setCourses(res.courses.filter((c) => c.lessons.length > 0)),
      () => !cancelled && setCourses([]),
    );
    return () => {
      cancelled = true;
    };
  }, []);
  return courses;
}

/** Training page: the three courses with their progress and the lesson to continue. */
export function LessonsCard() {
  const courses = useCourses();
  if (!courses || courses.length === 0) return null;
  const next = nextLesson(courses);
  return (
    <section className="card tr-card ls-entry" aria-labelledby="tr-lessons-title">
      <span className="card__tab" style={tabStyle("train")}>
        {t("lessons.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-lessons-title">
          {t("lessons.card.title")}
        </h2>
        <a className="section-head__link" {...linkProps(paths.lessons())}>
          {t("lessons.card.all")}
        </a>
      </div>
      {next ? (
        <a className="ls-entry__next" {...linkProps(paths.lesson(next.id))}>
          <span className="ls-entry__label">{lessonState(next) === "started" ? t("lessons.continue") : t("lessons.start")}</span>
          <span className="ls-entry__title">
            {next.side && <SideMark side={next.side} />}
            {next.title}
          </span>
          <ProgressBar share={lessonShare(next)} label={t("lessons.progressLabel", { done: next.done, total: next.total })} />
        </a>
      ) : (
        <p className="card__body pf-note">{t("lessons.card.allDone")}</p>
      )}
      <ul className="ls-entry__courses">
        {courses.map((course) => {
          const { done, total } = courseProgress(course);
          return (
            <li key={course.id}>
              <a className="ls-entry__course" {...linkProps(paths.lessons())}>
                <span className="ls-entry__name">{course.title}</span>
                <span className="ls-dots ls-entry__dots" aria-hidden="true">
                  {course.lessons.map((lesson) => (
                    <span key={lesson.id} className={`ls-dot${lesson.complete ? " is-done" : lesson.done > 0 ? " is-half" : ""}`} />
                  ))}
                </span>
                <span className="ls-entry__of">{t("lessons.course.progress", { done, total })}</span>
              </a>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Home: the next lesson, one tap away. */
export function LessonsTeaser() {
  const courses = useCourses();
  if (!courses || courses.length === 0) return null;
  const next = nextLesson(courses);
  const all = courses.flatMap((c) => c.lessons);
  const done = all.filter((l) => l.complete).length;
  const target = next ? paths.lesson(next.id) : paths.lessons();
  const cta = !next ? t("home.lessons.all") : lessonState(next) === "started" ? t("home.train.go") : t("home.train.start");
  return (
    <a className="card card--plain teaser teaser--train teaser--lessons" {...linkProps(target)}>
      <span className="card__tab card__tab--train">{t("lessons.tab")}</span>
      <span className="teaser__figure">
        <span className="teaser__number" aria-label={t("lessons.progressLabel", { done, total: all.length })}>
          {done}
          <span className="teaser__of">/{all.length}</span>
        </span>
      </span>
      <span className="teaser__text">
        <span className="teaser__weak">{next ? next.title : t("lessons.card.allDone")}</span>
        <span className="teaser__meta">{next ? courses.find((c) => c.lessons.some((l) => l.id === next.id))?.title : t("home.lessons.text")}</span>
      </span>
      <span className="teaser__cta">{cta}</span>
    </a>
  );
}
