/** Skills: what is installed, and each SKILL.md rendered. Read only. */

import { useEffect, useMemo, useState } from "react";
import { Icon, Spinner } from "../components/Icons";
import { Markdown } from "../components/Markdown";
import { TopBar } from "../components/Shell";
import type { SkillInfo } from "../lib/api";
import { useGary } from "../lib/context";
import { useLoad } from "../lib/hooks";
import { homePath } from "../lib/strings";
import { part } from "../lib/parts";

/** Skills grouped by category, sorted, filtered by a search over name and description. */
export function groupSkills(skills: SkillInfo[], q: string): [string, SkillInfo[]][] {
  const needle = q.trim().toLowerCase();
  const groups = new Map<string, SkillInfo[]>();
  for (const skill of skills) {
    if (needle && !`${skill.name} ${skill.description}`.toLowerCase().includes(needle)) continue;
    const key = skill.category ?? "";
    groups.set(key, [...(groups.get(key) ?? []), skill]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b)))
    .map(([key, list]) => [key, list.sort((x, y) => x.name.localeCompare(y.name))]);
}

function metaText(value: unknown): string {
  if (Array.isArray(value)) return value.map(metaText).join(", ");
  if (value && typeof value === "object") return JSON.stringify(value);
  return String(value ?? "");
}

export function Skills() {
  const { client } = useGary();
  const [q, setQ] = useState("");
  const [name, setName] = useState<string | null>(null);
  const list = useLoad(() => client.skills(), [client], 60_000);
  const skills = list.data?.skills ?? [];
  const groups = useMemo(() => groupSkills(skills, q), [skills, q]);
  const skill = useLoad(() => (name ? client.skill(name) : Promise.resolve(null)), [client, name]);

  useEffect(() => {
    if (!name && skills.length) setName(groups[0]?.[1][0]?.name ?? skills[0].name);
  }, [skills, groups, name]);

  const detail = skill.data && skill.data.name === name ? skill.data : null;
  const meta = detail
    ? Object.entries(detail.meta).filter(([key]) => !["name", "description"].includes(key))
    : [];

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Skills</b>
            {list.data && <span className="mut mono">{homePath(list.data.root)}</span>}
          </>
        }
      />
      <div className="sgrid">
        <aside {...part("card")} className="slist glass" data-testid="skills-list">
          <label className="srch">
            <Icon name="search" small />
            <input
              value={q}
              placeholder="Filter skills"
              aria-label="Filter skills"
              onChange={(e) => setQ(e.target.value)}
            />
            <kbd className="mono">{skills.length}</kbd>
          </label>
          <div className="sscroll">
            {list.error && <div className="none">{list.error.message}</div>}
            {list.data && skills.length === 0 && (
              <div className="none">
                No skills yet. Put a folder with a <span className="mono">SKILL.md</span> in{" "}
                <span className="mono">{homePath(list.data.root)}</span>.
              </div>
            )}
            {list.data && skills.length > 0 && groups.length === 0 && (
              <div className="none">Nothing matches.</div>
            )}
            {groups.map(([category, items]) => (
              <div key={category || "-"}>
                {category && <div className="lbl">{category}</div>}
                {items.map((item) => (
                  <button
                    key={item.name}
                    className={`skrow${item.name === name ? " sel" : ""}`}
                    onClick={() => setName(item.name)}
                  >
                    <b>{item.name}</b>
                    <span>{item.description}</span>
                  </button>
                ))}
              </div>
            ))}
          </div>
        </aside>
        <section {...part("card")} className="sread glass" data-testid="skill-detail">
          {!detail && name && !skill.error && (
            <div className="mnote">
              <Spinner /> Reading {name}…
            </div>
          )}
          {skill.error && <div className="mnote err">{skill.error.message}</div>}
          {detail && (
            <div className="sbody">
              <header className="shead">
                <div className="qi">
                  <Icon name="skills" />
                </div>
                <div>
                  <h1>{detail.name}</h1>
                  <p>{detail.description}</p>
                  <div className="stags">
                    {detail.category && <i className="chip wait">{detail.category}</i>}
                    <span className="mono mut" title={detail.path}>
                      {homePath(detail.path)}
                    </span>
                  </div>
                </div>
              </header>
              {(meta.length > 0 || detail.files.length > 0) && (
                <div className="smeta">
                  {meta.map(([key, value]) => (
                    <div className="kv" key={key}>
                      <span>{key}</span>
                      <b className="mono">{metaText(value)}</b>
                    </div>
                  ))}
                  {detail.files.length > 0 && (
                    <div className="kv files">
                      <span>Files</span>
                      <b className="mono">
                        {detail.files.map((file) => (
                          <span key={file}>
                            <Icon name="file" small />
                            {file}
                          </span>
                        ))}
                      </b>
                    </div>
                  )}
                </div>
              )}
              <Markdown source={detail.body} />
            </div>
          )}
        </section>
      </div>
    </>
  );
}
