import React, { useEffect, useMemo, useState } from 'react';
import { BookOpen, Database, Plus, UploadCloud } from 'lucide-react';
import { api, postJson } from '../../lib/api';
import { KnowledgePack, KnowledgeSource } from '../../types';
import { resolveSelectedPackId } from './knowledgePackSelection';
import { resolveV13VersionId } from './v13';

export const KnowledgePackPanel: React.FC = () => {
  const [versionId, setVersionId] = useState('');
  const [packs, setPacks] = useState<KnowledgePack[]>([]);
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [selectedPackId, setSelectedPackId] = useState('');
  const [packName, setPackName] = useState('音乐知识包');
  const [domainKey, setDomainKey] = useState('music');
  const [packType, setPackType] = useState('intervention');
  const [sourceTitle, setSourceTitle] = useState('基础知识');
  const [sourceContent, setSourceContent] = useState('和弦是多个音同时发声形成的结构。');
  const [availableFromAge, setAvailableFromAge] = useState(13);
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(false);

  const packTypeLabels: Record<string, string> = {
    intervention: '干预包',
    professional_domain: '专业域包',
    stage: '阶段包',
    base: '基础包',
  };

  const selectedPack = useMemo(
    () => packs.find((pack) => pack.pack_id === selectedPackId) || packs[0],
    [packs, selectedPackId],
  );

  const loadSources = async (packId: string) => {
    const result = await api<{ sources: KnowledgeSource[] }>(`/api/knowledge/packs/${encodeURIComponent(packId)}/sources`);
    setSources(result.sources);
  };

  const loadPacks = async (nextVersionId = versionId, preferredPackId = selectedPackId) => {
    if (!nextVersionId) return;
    const result = await api<{ packs: KnowledgePack[] }>(`/api/knowledge/packs?version_id=${encodeURIComponent(nextVersionId)}`);
    setPacks(result.packs);
    const nextPackId = resolveSelectedPackId(result.packs, selectedPackId, preferredPackId);
    setSelectedPackId(nextPackId);
    if (nextPackId) {
      await loadSources(nextPackId);
    } else {
      setSources([]);
    }
  };

  const createPack = async () => {
    if (!versionId || !packName.trim()) return;
    setLoading(true);
    setMessage('');
    try {
      const pack = await postJson<KnowledgePack>('/api/knowledge/packs', {
        version_id: versionId,
        pack_key: `${domainKey.trim() || 'domain'}_${Date.now()}`,
        pack_type: packType,
        display_name: packName.trim(),
        domain_key: domainKey.trim(),
        risk_level: 'low',
      });
      setMessage('已创建知识包');
      await loadPacks(versionId, pack.pack_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '创建失败');
    } finally {
      setLoading(false);
    }
  };

  const importSource = async () => {
    if (!selectedPack || !sourceTitle.trim() || !sourceContent.trim()) return;
    setLoading(true);
    setMessage('');
    try {
      await postJson<KnowledgeSource>(`/api/knowledge/packs/${encodeURIComponent(selectedPack.pack_id)}/sources`, {
        title: sourceTitle.trim(),
        content: sourceContent.trim(),
        available_from_age: availableFromAge,
      });
      setMessage('导入完成');
      await loadSources(selectedPack.pack_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '导入失败');
    } finally {
      setLoading(false);
    }
  };

  const publishPack = async () => {
    if (!selectedPack) return;
    setLoading(true);
    setMessage('');
    try {
      const published = await postJson<KnowledgePack>(
        `/api/knowledge/packs/${encodeURIComponent(selectedPack.pack_id)}/publish`,
        {},
      );
      setMessage('知识包已发布，满足条件的人生节点会自动解锁');
      await loadPacks(versionId, published.pack_id);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '发布失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    resolveV13VersionId()
      .then(async (resolved) => {
        if (cancelled) return;
        setVersionId(resolved);
        await loadPacks(resolved);
      })
      .catch((error) => setMessage(error instanceof Error ? error.message : '加载失败'))
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Sources are loaded when packs are fetched or when a pack button is clicked.

  return (
    <div className="h-full min-h-0 grid grid-cols-1 xl:grid-cols-[320px_1fr] gap-4">
      <div className="min-h-0 overflow-y-auto rounded-[8px] border border-black/[0.06] bg-white p-4">
        <div className="flex items-center gap-2 text-[14px] font-semibold text-black">
          <Database size={16} /> 知识包
        </div>

        <div className="mt-4 grid gap-2">
          <input
            value={packName}
            onChange={(event) => setPackName(event.target.value)}
            className="h-10 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-3 text-[13px] outline-none focus:border-black"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              value={domainKey}
              onChange={(event) => setDomainKey(event.target.value)}
              className="h-10 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-3 text-[13px] outline-none focus:border-black"
            />
            <select
              value={packType}
              onChange={(event) => setPackType(event.target.value)}
              className="h-10 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-3 text-[13px] outline-none focus:border-black"
            >
              <option value="intervention">{packTypeLabels.intervention}</option>
              <option value="professional_domain">{packTypeLabels.professional_domain}</option>
              <option value="stage">{packTypeLabels.stage}</option>
              <option value="base">{packTypeLabels.base}</option>
            </select>
          </div>
          <button
            onClick={createPack}
            disabled={loading || !versionId}
            className="inline-flex h-10 items-center justify-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
          >
            <Plus size={16} /> 新建知识包
          </button>
        </div>

        <div className="mt-4 space-y-2">
          {packs.map((pack) => (
            <button
              key={pack.pack_id}
              onClick={() => {
                setSelectedPackId(pack.pack_id);
                loadSources(pack.pack_id).catch((error) => setMessage(error instanceof Error ? error.message : '加载失败'));
              }}
              className={`w-full rounded-[8px] border px-3 py-3 text-left text-[13px] transition ${
                selectedPack?.pack_id === pack.pack_id
                  ? 'border-black bg-black text-white'
                  : 'border-black/[0.06] bg-[#FAFAFC] text-gray-700 hover:bg-black/[0.04]'
              }`}
            >
              <div className="font-semibold">{pack.display_name}</div>
              <div className="mt-1 text-[12px] opacity-70">{pack.pack_type} / {pack.domain_key || pack.pack_key}</div>
            </button>
          ))}
          {!packs.length && (
            <div className="rounded-[8px] border border-dashed border-black/[0.12] px-3 py-6 text-center text-[12px] text-gray-400">
              暂无知识包
            </div>
          )}
        </div>
      </div>

      <div className="min-h-0 overflow-y-auto rounded-[8px] border border-black/[0.06] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-black">
            <BookOpen size={16} /> 知识内容
          </div>
          <button
            onClick={publishPack}
            disabled={loading || !selectedPack || selectedPack.status === 'published'}
            className="inline-flex h-9 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
          >
            <UploadCloud size={15} /> {selectedPack?.status === 'published' ? '已发布' : '发布知识包'}
          </button>
        </div>

        {selectedPack && (
          <div className="mt-3 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-3 py-2 text-[12px] text-gray-600">
            当前状态：<span className="font-semibold text-gray-900">{selectedPack.status}</span>
          </div>
        )}

        {message && <p className="mt-3 text-[12px] font-medium text-gray-500">{message}</p>}

        <div className="mt-4 grid gap-3 rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] p-3">
          <div className="grid grid-cols-1 sm:grid-cols-[1fr_120px] gap-2">
            <input
              value={sourceTitle}
              onChange={(event) => setSourceTitle(event.target.value)}
              className="h-10 rounded-[8px] border border-black/[0.06] bg-white px-3 text-[13px] outline-none focus:border-black"
            />
            <input
              type="number"
              min={0}
              value={availableFromAge}
              onChange={(event) => setAvailableFromAge(Number(event.target.value) || 0)}
              className="h-10 rounded-[8px] border border-black/[0.06] bg-white px-3 text-[13px] outline-none focus:border-black"
            />
          </div>
          <textarea
            value={sourceContent}
            onChange={(event) => setSourceContent(event.target.value)}
            className="min-h-[110px] w-full resize-none rounded-[8px] border border-black/[0.06] bg-white px-3 py-2 text-[13px] outline-none focus:border-black"
          />
          <button
            onClick={importSource}
            disabled={loading || !selectedPack}
            className="inline-flex h-9 items-center justify-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white disabled:opacity-50"
          >
            <Plus size={15} /> 导入到选中知识包
          </button>
        </div>

        <div className="mt-4 grid gap-2">
          {sources.map((source) => (
            <div key={source.source_id} className="rounded-[8px] border border-black/[0.06] bg-[#FAFAFC] px-3 py-3">
              <div className="text-[13px] font-semibold text-black">{source.title}</div>
              <div className="mt-2 whitespace-pre-wrap text-[13px] leading-relaxed text-gray-600">{source.content}</div>
            </div>
          ))}
          {!sources.length && (
            <div className="rounded-[8px] border border-dashed border-black/[0.12] px-3 py-8 text-center text-[12px] text-gray-400">
              选中知识包后，可以在这里查看和导入知识内容。
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

