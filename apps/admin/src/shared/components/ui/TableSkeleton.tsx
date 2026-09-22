import { Card, CardContent } from './Card';
import { Skeleton } from './Skeleton';

interface TableSkeletonProps {
  columns?: number;
  rows?: number;
  showHeader?: boolean;
}

export function TableSkeleton({
  columns = 4,
  rows = 5,
  showHeader = true,
}: TableSkeletonProps) {
  return (
    <Card>
      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            {showHeader && (
              <thead className="bg-muted/50">
                <tr>
                  {Array.from({ length: columns }).map((_, i) => (
                    <th key={i} className="py-3 px-4 text-left">
                      <Skeleton className="h-4 w-24" />
                    </th>
                  ))}
                </tr>
              </thead>
            )}
            <tbody>
              {Array.from({ length: rows }).map((_, rowIdx) => (
                <tr key={rowIdx} className="border-t">
                  {Array.from({ length: columns }).map((_, colIdx) => (
                    <td key={colIdx} className="py-3.5 px-4">
                      <Skeleton
                        className={`h-4 ${
                          colIdx === 0
                            ? 'w-36'
                            : colIdx === columns - 1
                            ? 'w-16 ml-auto'
                            : 'w-24'
                        }`}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}
