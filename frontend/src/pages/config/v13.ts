import { ApiError, api, postJson } from '../../lib/api';

interface VersionRecord {
  version_id: string;
  version_no: string;
  version_name: string;
}

export const DEFAULT_V13_VERSION_ID = 'v1_3';

export const resolveV13VersionId = async (): Promise<string> => {
  const listed = await api<{ versions: VersionRecord[] }>('/api/versions');
  const existing = listed.versions.find((version) => (
    version.version_id === DEFAULT_V13_VERSION_ID || version.version_no === 'V1.3'
  ));
  if (existing) return existing.version_id;

  try {
    const created = await postJson<VersionRecord>('/api/versions', {
      version_id: DEFAULT_V13_VERSION_ID,
      version_no: 'V1.3',
      version_name: '人生树 RAG',
      status: 'draft',
    });
    return created.version_id;
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      const refreshed = await api<{ versions: VersionRecord[] }>('/api/versions');
      const found = refreshed.versions.find((version) => (
        version.version_id === DEFAULT_V13_VERSION_ID || version.version_no === 'V1.3'
      ));
      if (found) return found.version_id;
    }
    throw error;
  }
};
