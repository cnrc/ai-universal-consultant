'use client';

import { useState } from 'react';

// Данные из прототипа
const ORGANIZATIONS = [
  { id: 'org_7f3ac9de1b204', name: 'ООО «Ромашка Ритейл»', desc: 'Розничная сеть, консультант по товарам', status: 'active', created: '12.03.2026' },
  { id: 'org_8a4bd0ef2c315', name: '«ТехноСервис Плюс»', desc: 'Поддержка клиентов SaaS-продукта', status: 'active', created: '02.04.2026' },
  { id: 'org_9b5ce1f03d426', name: '«Северная клиника»', desc: 'Запись и консультации пациентов', status: 'archived', created: '18.01.2026' },
];

export function OrganizationsPage() {
  const [searchQuery, setSearchQuery] = useState('');

  const filtered = ORGANIZATIONS.filter(
    (org) =>
      org.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      org.desc.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="space-y-6">
      {/* Header — как в прототипе */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Организации</h1>
          <p className="text-muted-foreground text-sm mt-1">
            Управление всеми организациями системы
          </p>
        </div>
        <button className="btn btn-primary">
          <span dangerouslySetInnerHTML={{ __html: I.plus }} />
          Создать организацию
        </button>
      </div>

      {/* Поиск + фильтры — как в прототипе */}
      <div className="flex items-center gap-4">
        <div className="relative flex-1 max-w-md">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
            <span dangerouslySetInnerHTML={{ __html: I.search }} />
          </span>
          <input
            type="text"
            placeholder="Поиск по названию или описанию..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-4 py-2 rounded-lg border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </div>
      </div>

      {/* Таблица — как в прототипе */}
      <div className="card">
        <table className="w-full">
          <thead>
            <tr className="border-b">
              <th className="text-left py-3 px-4 text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Название
              </th>
              <th className="text-left py-3 px-4 text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Описание
              </th>
              <th className="text-left py-3 px-4 text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Статус
              </th>
              <th className="text-left py-3 px-4 text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Создана
              </th>
              <th className="text-right py-3 px-4 text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Действия
              </th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-center py-8 text-muted-foreground">
                  Ничего не найдено
                </td>
              </tr>
            ) : (
              filtered.map((org) => (
                <tr key={org.id} className="border-b hover:bg-muted/50 transition-colors">
                  <td className="py-3 px-4 font-medium">
                    <a
                      href="#"
                      className="cursor-pointer hover:text-primary"
                      onClick={(e) => { e.preventDefault(); /* go to detail */ }}
                    >
                      {org.name}
                    </a>
                  </td>
                  <td className="py-3 px-4 text-muted-foreground">{org.desc}</td>
                  <td className="py-3 px-4">
                    <span className={`badge ${org.status === 'active' ? 'badge-success' : 'badge-pending'}`}>
                      <span className="badge-dot" />
                      {org.status === 'active' ? 'Активна' : 'Архив'}
                    </span>
                  </td>
                  <td className="py-3 px-4 font-mono text-sm text-muted-foreground">
                    {org.created}
                  </td>
                  <td className="py-3 px-4 text-right">
                    <button
                      className="btn btn-sm btn-ghost"
                      onClick={() => console.log('Edit:', org)}
                    >
                      <span dangerouslySetInnerHTML={{ __html: I.edit }} />
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Иконки из прототипа
const I = {
  plus: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
  search: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
  edit: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4Z"/></svg>',
};