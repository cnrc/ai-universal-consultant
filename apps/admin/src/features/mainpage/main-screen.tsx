import { CompCard } from "./components/comp-card"

const mockUsers = [
  { id: '1', name: 'Компания 1' },
  { id: '2', name: 'Компания 2' },
  { id: '3', name: 'Компания 3' },
  { id: '4', name: 'Компания 1' },
  { id: '5', name: 'Компания 2' },
  { id: '6', name: 'Компания 3' },
]

export function MainScreen() {
  return (
    <main className="flex items-center justify-center min-h-[80vh]">
    <div className="p-8 border-border border-2 w-[95%] my-5 mx-5 min-h-[80vh] bg-secondary" >
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 p-8">
      {mockUsers.map((company) => (
        <CompCard 
          key={company.id} 
          id={company.id} 
          name={company.name} 
        />
      ))}
    </div>

    </div>
    </main>
  )
}