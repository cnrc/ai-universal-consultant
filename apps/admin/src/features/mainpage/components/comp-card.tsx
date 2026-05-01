'use client'
import Link from 'next/link'

interface CompCardProps {
  id: string
  name: string
}

export function CompCard({ id, name}: CompCardProps) {
  return (
    <Link href={`/company/${id}`} className="block">
      <div className="p-12 border-2 border-border hover:border-primary transition-colors bg-card text-card-foreground">
        <h3 className="text-lg font-bold">{name}</h3>
      </div>
    </Link>
  )
}
