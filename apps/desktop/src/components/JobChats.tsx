/**
 * Chats without a job (API 46): what a deleted job's runs left behind and never delivered, and runs
 * too old for their job to list. No other list shows them. Each can be opened or deleted.
 */

import { useState } from "react";
import { JOB_CHATS_API, type SessionSummary } from "../lib/api";
import { cacheKey, invalidate } from "../lib/cache";
import { useGary } from "../lib/context";
import { useCached } from "../lib/hooks";
import { part } from "../lib/parts";
import { ago, sessionTitle } from "../lib/strings";
import { askGary } from "./Guard";
import { Icon, Spinner } from "./Icons";

const FIRST = 20;

export function JobChats({ kick, onOpen }: { kick: number; onOpen: (id: string) => void }) {
  const { client, health } = useGary();
  const [limit, setLimit] = useState(FIRST);
  const [gone, setGone] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const known = (health.api ?? 1) >= JOB_CHATS_API;
  const left = useCached(
    known ? cacheKey(client, `job-chats:${limit}`) : null,
    () => (known ? client.jobChats(limit) : Promise.resolve({ chats: [], total: 0 })),
    [client, known, limit, kick, gone],
    60_000,
  );
  const chats = left.data?.chats ?? [];
  const total = left.data?.total ?? 0;
  if (!known || (!chats.length && !problem)) return null;

  const remove = async (chat: SessionSummary) => {
    setBusy(chat.id);
    setProblem(null);
    try {
      // in his own card too, while a theme's stylesheet is worn (Guard.tsx)
      const yes = await askGary({
        title: "Delete this chat for good?",
        lines: [sessionTitle(chat.title, chat.id), "Its messages, its subagents' chats and its uploads go. It cannot be brought back."],
        yes: "Delete",
        danger: true,
      });
      if (!yes) return;
      await client.deleteSession(chat.id);
      setAsking(null);
      invalidate(cacheKey(client, "job-chats"), { refetch: false });
      setGone((n) => n + 1);
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div data-testid="job-chats">
      <div {...part("section-heading")} className="sh" style={{ marginTop: 20 }}>
        <h2>Chats without a job</h2>
        <span className="mut">{total}</span>
      </div>
      <p className="fine">From jobs that are deleted, or runs too old for their job to list. They are in no other list.</p>
      <div className="runs" style={{ marginTop: 8 }}>
        {chats.map((chat) => (
          <div key={chat.id} className="run glass" data-testid="job-chat">
            <div className="jchat">
              <button className="rhead" onClick={() => onOpen(chat.id)}>
                <Icon name="chat" small className="mut" />
                <span className="rfirst">{sessionTitle(chat.title, chat.id)}</span>
                <em className="mono">{ago(chat.updated_at)}</em>
              </button>
              <button
                {...part("button", "button-icon")}
                className="tb sm"
                aria-label={`Delete the chat ${sessionTitle(chat.title, chat.id)}`}
                title="Delete chat"
                onClick={() => setAsking(asking === chat.id ? null : chat.id)}
              >
                <Icon name="trash" small />
              </button>
            </div>
            {asking === chat.id && (
              <div className="confirm jchat-ask">
                <span>Its messages, its subagents&apos; chats and its uploads go. It cannot be brought back.</span>
                <div className="acts">
                  <button
                    {...part("button", "button-danger")}
                    className="ab danger solid"
                    disabled={busy !== null}
                    onClick={() => void remove(chat)}
                    data-testid="job-chat-delete"
                  >
                    {busy === chat.id ? <Spinner /> : <Icon name="trash" small />}
                    Delete chat
                  </button>
                  <button {...part("button")} className="ab" onClick={() => setAsking(null)}>
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
      {problem && <div className="row-note err">{problem}</div>}
      {total > chats.length && (
        <button className="linkish" style={{ marginTop: 8 }} onClick={() => setLimit((n) => Math.min(n * 5, 500))}>
          Show more
        </button>
      )}
    </div>
  );
}
