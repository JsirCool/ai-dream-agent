import React, { useMemo, useState } from 'react';
import { BrainCircuit, CheckCircle2, Edit3, Layers3, RotateCcw, Save } from 'lucide-react';
import { SkillDistillationPanel } from './SkillDistillationPanel';
import {
  SYSTEM_SKILL_DEFINITIONS,
  SYSTEM_SKILL_DRAFTS_STORAGE_KEY,
  SystemSkillDraft,
  buildSystemSkillSaveConfirmation,
  mergeSystemSkillDrafts,
} from './skillManagementModel';

type SkillManagementTab = 'system' | 'distilled';

const loadDrafts = (): Record<string, SystemSkillDraft> => {
  try {
    const raw = localStorage.getItem(SYSTEM_SKILL_DRAFTS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
};

export const SkillManagementPanel: React.FC = () => {
  const [tab, setTab] = useState<SkillManagementTab>('distilled');
  const [drafts, setDrafts] = useState<Record<string, SystemSkillDraft>>(loadDrafts);
  const skills = useMemo(() => mergeSystemSkillDrafts(SYSTEM_SKILL_DEFINITIONS, drafts), [drafts]);
  const [selectedKey, setSelectedKey] = useState(skills[0]?.key || '');
  const selectedSkill = skills.find((skill) => skill.key === selectedKey) || skills[0];
  const [isEditing, setIsEditing] = useState(false);
  const [editorContent, setEditorContent] = useState(selectedSkill?.content || '');
  const [pendingSave, setPendingSave] = useState(false);
  const [message, setMessage] = useState('');

  const selectSkill = (key: string) => {
    const next = skills.find((skill) => skill.key === key);
    if (!next) return;
    setSelectedKey(key);
    setIsEditing(false);
    setPendingSave(false);
    setEditorContent(next.content);
    setMessage('');
  };

  const startEditing = () => {
    if (!selectedSkill) return;
    setEditorContent(selectedSkill.content);
    setIsEditing(true);
    setMessage('');
  };

  const confirmSave = () => {
    if (!selectedSkill) return;
    const nextDrafts = {
      ...drafts,
      [selectedSkill.key]: {
        content: editorContent,
        updatedAt: new Date().toISOString(),
      },
    };
    localStorage.setItem(SYSTEM_SKILL_DRAFTS_STORAGE_KEY, JSON.stringify(nextDrafts));
    setDrafts(nextDrafts);
    setIsEditing(false);
    setPendingSave(false);
    setMessage(`已保存「${selectedSkill.name}」`);
  };

  const resetSelected = () => {
    if (!selectedSkill) return;
    const nextDrafts = { ...drafts };
    delete nextDrafts[selectedSkill.key];
    localStorage.setItem(SYSTEM_SKILL_DRAFTS_STORAGE_KEY, JSON.stringify(nextDrafts));
    setDrafts(nextDrafts);
    const original = SYSTEM_SKILL_DEFINITIONS.find((skill) => skill.key === selectedSkill.key);
    setEditorContent(original?.content || '');
    setIsEditing(false);
    setPendingSave(false);
    setMessage(`已恢复「${selectedSkill.name}」默认内容`);
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex shrink-0 items-center justify-between gap-3 rounded-[8px] border border-black/[0.06] bg-white px-3 py-2">
        <div className="inline-flex rounded-[8px] bg-[#F4F5F7] p-1">
          <button
            type="button"
            onClick={() => setTab('distilled')}
            className={`inline-flex h-9 items-center gap-2 rounded-[7px] px-3 text-[13px] font-semibold ${
              tab === 'distilled' ? 'bg-black text-white' : 'text-gray-600 hover:bg-white'
            }`}
          >
            <BrainCircuit size={15} /> skill沉淀
          </button>
          <button
            type="button"
            onClick={() => setTab('system')}
            className={`inline-flex h-9 items-center gap-2 rounded-[7px] px-3 text-[13px] font-semibold ${
              tab === 'system' ? 'bg-black text-white' : 'text-gray-600 hover:bg-white'
            }`}
          >
            <Layers3 size={15} /> 系统内置 Skill
          </button>
        </div>
        <div className="hidden text-[12px] font-medium text-gray-400 md:block">
          系统能力负责平台逻辑，沉淀能力来自验证后的候选 skill。
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        {tab === 'system' ? (
          <div className="grid h-full min-h-0 grid-cols-1 gap-3 xl:grid-cols-[340px_minmax(0,1fr)]">
            <section className="flex min-h-0 flex-col overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
              <div className="flex shrink-0 items-center justify-between border-b border-black/[0.05] px-3 py-2">
                <div className="text-[13px] font-bold text-gray-950">系统 Skill 列表</div>
                <span className="text-[12px] font-semibold text-gray-400">{skills.length}</span>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                {skills.map((skill) => (
                  <button
                    key={skill.key}
                    type="button"
                    onClick={() => selectSkill(skill.key)}
                    className={`w-full border-b border-black/[0.04] px-3 py-3 text-left transition last:border-0 ${
                      selectedSkill?.key === skill.key ? 'bg-blue-50/80' : 'hover:bg-gray-50'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="truncate text-[14px] font-bold text-gray-950">{skill.name}</div>
                        <div className="mt-1 text-[12px] font-semibold text-gray-400">{skill.category}</div>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        {skill.isCustomized && (
                          <span className="rounded-[6px] bg-blue-100 px-2 py-1 text-[11px] font-bold text-blue-700">
                            已编辑
                          </span>
                        )}
                        <span className="rounded-[6px] bg-gray-100 px-2 py-1 text-[11px] font-bold text-gray-500">
                          {skill.status}
                        </span>
                      </div>
                    </div>
                    <p className="mt-2 line-clamp-2 text-[12px] leading-5 text-gray-500">{skill.description}</p>
                  </button>
                ))}
              </div>
            </section>

            {selectedSkill && (
              <section className="flex min-h-0 flex-col overflow-hidden rounded-[8px] border border-black/[0.06] bg-white">
                <div className="shrink-0 border-b border-black/[0.05] p-4">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-[18px] font-bold text-gray-950">{selectedSkill.name}</h2>
                        <span className="rounded-[6px] bg-gray-100 px-2 py-1 text-[11px] font-bold text-gray-500">
                          {selectedSkill.status}
                        </span>
                        {selectedSkill.isCustomized && (
                          <span className="rounded-[6px] bg-blue-100 px-2 py-1 text-[11px] font-bold text-blue-700">
                            本地已编辑
                          </span>
                        )}
                      </div>
                      <p className="mt-2 max-w-[920px] text-[13px] leading-6 text-gray-600">{selectedSkill.description}</p>
                      <div className="mt-2 text-[12px] text-gray-500">
                        <span className="font-bold text-gray-700">触发：</span>{selectedSkill.triggerRule}
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-wrap gap-2">
                      {isEditing ? (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              setIsEditing(false);
                              setEditorContent(selectedSkill.content);
                            }}
                            className="h-9 rounded-[8px] px-3 text-[13px] font-semibold text-gray-600 hover:bg-black/[0.04]"
                          >
                            取消
                          </button>
                          <button
                            type="button"
                            onClick={() => setPendingSave(true)}
                            className="inline-flex h-9 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white"
                          >
                            <Save size={15} /> 保存
                          </button>
                        </>
                      ) : (
                        <>
                          {selectedSkill.isCustomized && (
                            <button
                              type="button"
                              onClick={resetSelected}
                              className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-black/[0.08] px-3 text-[13px] font-semibold text-gray-700 hover:bg-black/[0.04]"
                            >
                              <RotateCcw size={15} /> 恢复默认
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={startEditing}
                            className="inline-flex h-9 items-center gap-2 rounded-[8px] bg-black px-3 text-[13px] font-semibold text-white"
                          >
                            <Edit3 size={15} /> 编辑
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  {message && (
                    <div className="mt-3 inline-flex items-center gap-2 rounded-[8px] border border-emerald-100 bg-emerald-50 px-3 py-2 text-[12px] font-semibold text-emerald-700">
                      <CheckCircle2 size={14} /> {message}
                    </div>
                  )}
                </div>

                <div className="min-h-0 flex-1 overflow-hidden p-4">
                  {isEditing ? (
                    <textarea
                      value={editorContent}
                      onChange={(event) => setEditorContent(event.target.value)}
                      className="h-full min-h-[420px] w-full resize-none rounded-[8px] border border-black/[0.08] bg-[#0F172A] p-4 font-mono text-[13px] leading-6 text-slate-100 outline-none focus:border-blue-400"
                    />
                  ) : (
                    <pre className="h-full min-h-[420px] overflow-auto rounded-[8px] border border-black/[0.08] bg-[#F7F8FA] p-4 whitespace-pre-wrap text-[13px] leading-6 text-gray-800">
                      {selectedSkill.content}
                    </pre>
                  )}
                </div>
              </section>
            )}
          </div>
        ) : (
          <SkillDistillationPanel />
        )}
      </div>

      {pendingSave && selectedSkill && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 px-4">
          <div className="w-full max-w-[420px] rounded-[8px] border border-black/[0.08] bg-white p-5 shadow-[0_24px_80px_rgba(15,23,42,0.22)]">
            <h3 className="text-[17px] font-bold text-gray-950">确认保存</h3>
            <p className="mt-2 text-[13px] leading-6 text-gray-600">{buildSystemSkillSaveConfirmation(selectedSkill)}</p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingSave(false)}
                className="h-9 rounded-[8px] px-4 text-[13px] font-semibold text-gray-600 hover:bg-black/[0.04]"
              >
                取消
              </button>
              <button
                type="button"
                onClick={confirmSave}
                className="h-9 rounded-[8px] bg-black px-4 text-[13px] font-semibold text-white"
              >
                确认保存
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
