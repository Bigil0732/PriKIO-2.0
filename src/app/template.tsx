'use client'

import { motion } from 'framer-motion'
import { usePathname } from 'next/navigation'

export default function Template({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()

  return (
    <motion.div
      key={pathname}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ 
        duration: 0.4, 
        ease: [0.16, 1, 0.3, 1] 
      }}
      style={{ 
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        width: '100%', 
        flex: 1
      }}
    >
      {children}
    </motion.div>
  )
}
