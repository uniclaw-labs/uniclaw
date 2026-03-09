import { Lock, Unlock } from "lucide-react";

interface Props {
  isLocked: boolean | null;
}

export default function DoorDiagram({ isLocked }: Props) {
  if (isLocked == null) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Lock className="h-4 w-4" />
        Lock status unknown
      </div>
    );
  }

  return (
    <div
      className={`flex items-center gap-2 text-sm font-medium ${
        isLocked ? "text-success" : "text-warning"
      }`}
    >
      {isLocked ? (
        <>
          <Lock className="h-4 w-4" />
          Locked
        </>
      ) : (
        <>
          <Unlock className="h-4 w-4" />
          Unlocked
        </>
      )}
    </div>
  );
}
