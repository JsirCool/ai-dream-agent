export type PackIdentity = {
  pack_id: string;
};

export function resolveSelectedPackId(
  packs: PackIdentity[],
  selectedPackId: string,
  preferredPackId = '',
): string {
  const preferred = preferredPackId ? packs.find((pack) => pack.pack_id === preferredPackId) : undefined;
  if (preferred) {
    return preferred.pack_id;
  }

  const current = selectedPackId ? packs.find((pack) => pack.pack_id === selectedPackId) : undefined;
  if (current) {
    return current.pack_id;
  }

  return packs[0]?.pack_id || '';
}
