import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { LessonDetail } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { errorText, tabStyle, useTrainingHeartbeat } from "../training/common";
import { SolveFrame } from "../training/SolveFrame";
import { BoardPlaceholder } from "../training/TrainBoard";
import { RepertoireLesson } from "./RepertoireLesson";
import { StepsLesson } from "./StepsLesson";

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; lesson: LessonDetail };

/** One lesson: guided steps (mates, endgames) or an opening repertoire. */
export function LessonScreen({ id }: { id: string }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [reload, setReload] = useState(0);

  useTrainingHeartbeat();

  useEffect(() => {
    let cancelled = false;
    setLoad({ kind: "loading" });
    api.lesson(id).then(
      (lesson) => !cancelled && setLoad({ kind: "ready", lesson }),
      (error) => !cancelled && setLoad({ kind: "error", message: errorText(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [id, reload]);

  const update = useCallback((change: (lesson: LessonDetail) => LessonDetail) => {
    setLoad((current) => (current.kind === "ready" ? { kind: "ready", lesson: change(current.lesson) } : current));
  }, []);

  if (load.kind === "ready") {
    const { lesson } = load;
    if (lesson.kind === "repertoire" && lesson.repertoire) return <RepertoireLesson key={id} lesson={lesson} rep={lesson.repertoire} onUpdate={update} />;
    if (lesson.kind === "steps" && lesson.steps) return <StepsLesson lesson={lesson} onUpdate={update} />;
  }

  return (
    <SolveFrame
      className="solve--lesson"
      pill={t("lessons.tab")}
      meta={load.kind === "loading" ? t("lesson.loading") : undefined}
      back={paths.lessons()}
      backLabel={t("lesson.back")}
      busy={load.kind === "loading"}
      board={<BoardPlaceholder />}
      side={
        <section className="card rv-card solve__card" aria-labelledby="lesson-title">
          <span className="card__tab" style={tabStyle("train")}>
            {t("lessons.tab")}
          </span>
          {load.kind === "loading" ? (
            <div className="solve__skel" aria-label={t("lesson.loading")} />
          ) : (
            <div className="solve__body">
              <h2 className="card__title" id="lesson-title">
                {t("lessons.tab")}
              </h2>
              <p className="notice notice--error" role="alert">
                {load.kind === "error" ? load.message : t("lesson.unsupported")}
              </p>
              <div className="rv-practice__actions">
                <button type="button" className="btn btn--quiet" onClick={() => setReload((r) => r + 1)}>
                  {t("training.retry")}
                </button>
                <a className="btn btn--quiet" {...linkProps(paths.lessons())}>
                  {t("lesson.back")}
                </a>
              </div>
            </div>
          )}
        </section>
      }
    />
  );
}
