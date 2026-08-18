/**
 * WatchVoteBar — Inline watch and vote controls for entity detail views.
 * Usage: <WatchVoteBar entityType="work_item" entityId={id} showVote={true} />
 */
import { useState, useEffect } from 'react';
import { Eye, EyeOff, ThumbsUp, Users } from 'lucide-react';
import { watchesApi, votesApi } from '../api/client';

export default function WatchVoteBar({ entityType, entityId, showVote = false }) {
  const [watching, setWatching] = useState(false);
  const [watchCount, setWatchCount] = useState(0);
  const [voteCount, setVoteCount] = useState(0);
  const [votedByMe, setVotedByMe] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!entityId) return;
    setLoading(true);

    const promises = [
      watchesApi.check(entityType, entityId).then(r => setWatching(r.data.watching)),
      watchesApi.count(entityType, entityId).then(r => setWatchCount(r.data.count)),
    ];

    if (showVote) {
      promises.push(
        votesApi.summary(entityType, entityId).then(r => {
          setVoteCount(r.data.vote_count);
          setVotedByMe(r.data.voted_by_me);
        })
      );
    }

    Promise.allSettled(promises).finally(() => setLoading(false));
  }, [entityType, entityId, showVote]);

  const toggleWatch = async () => {
    try {
      if (watching) {
        await watchesApi.remove(entityType, entityId);
        setWatching(false);
        setWatchCount(c => Math.max(0, c - 1));
      } else {
        await watchesApi.add({ entity_type: entityType, entity_id: entityId });
        setWatching(true);
        setWatchCount(c => c + 1);
      }
    } catch (err) {
      console.error('Watch toggle failed:', err);
    }
  };

  const toggleVote = async () => {
    try {
      if (votedByMe) {
        await votesApi.remove(entityType, entityId);
        setVotedByMe(false);
        setVoteCount(c => Math.max(0, c - 1));
      } else {
        await votesApi.add({ entity_type: entityType, entity_id: entityId });
        setVotedByMe(true);
        setVoteCount(c => c + 1);
      }
    } catch (err) {
      console.error('Vote toggle failed:', err);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center gap-3">
        <div className="h-8 w-20 bg-gray-100 rounded animate-pulse" />
        {showVote && <div className="h-8 w-16 bg-gray-100 rounded animate-pulse" />}
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <WatchButton watching={watching} watchCount={watchCount} onToggle={toggleWatch} />
      {showVote && <VoteButton votedByMe={votedByMe} voteCount={voteCount} onToggle={toggleVote} />}
    </div>
  );
}

function WatchButton({ watching, watchCount, onToggle }) {
  return (
    <button
      onClick={onToggle}
      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-all ${
        watching
          ? 'bg-blue-50 text-blue-600 border border-blue-200 hover:bg-blue-100'
          : 'bg-gray-50 text-gray-500 border border-gray-200 hover:bg-gray-100 hover:text-gray-700'
      }`}
      title={watching ? '取消关注' : '关注此实体'}
    >
      {watching ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
      <span>{watching ? '关注中' : '关注'}</span>
      {watchCount > 0 && (
        <span className="inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 text-[11px] bg-gray-200 text-gray-600 rounded-full">
          {watchCount}
        </span>
      )}
    </button>
  );
}

function VoteButton({ votedByMe, voteCount, onToggle }) {
  return (
    <button
      onClick={onToggle}
      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-all ${
        votedByMe
          ? 'bg-amber-50 text-amber-600 border border-amber-200 hover:bg-amber-100'
          : 'bg-gray-50 text-gray-500 border border-gray-200 hover:bg-gray-100 hover:text-gray-700'
      }`}
      title={votedByMe ? '取消投票' : '投票支持'}
    >
      <ThumbsUp className={`w-3.5 h-3.5 ${votedByMe ? 'fill-current' : ''}`} />
      <span>{voteCount}</span>
    </button>
  );
}
