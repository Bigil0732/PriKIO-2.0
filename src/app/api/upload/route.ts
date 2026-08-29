import { NextResponse } from 'next/server'
import { createClient } from '@/lib/supabase/server'


export async function POST(request: Request) {
  try {
    const formData = await request.formData()
    const file = formData.get('file') as File | null

    if (!file) {
      return NextResponse.json({ error: 'No file provided' }, { status: 400 })
    }

    const supabase = await createClient()
    const jobId = crypto.randomUUID()
    
    // Upload file to Supabase Storage
    const storagePath = `${jobId}/${file.name}`
    const buffer = await file.arrayBuffer()
    
    const { data: storageData, error: storageError } = await supabase.storage
      .from('documents')
      .upload(storagePath, buffer, { 
        upsert: true,
        contentType: file.type
      })

    if (storageError) {
      console.error('Storage error:', storageError)
      return NextResponse.json({ error: 'Failed to upload file to storage' }, { status: 500 })
    }

    // Generate a signed URL for the uploaded file (valid for 24 hours)
    let signedUrl = ''
    try {
      const { data: signedUrlData, error: signedUrlError } = await supabase.storage
        .from('documents')
        .createSignedUrl(storagePath, 60 * 60 * 24)
      
      if (signedUrlError) {
        console.error('Signed URL generation error:', signedUrlError)
      } else if (signedUrlData) {
        signedUrl = signedUrlData.signedUrl
      }
    } catch (err) {
      console.error('Signed URL exception:', err)
    }

    // Determine total pages via simple PDF text matching
    let pageCount = 1
    if (file.type === 'application/pdf') {
      const text = Buffer.from(buffer).toString('latin1')
      const matches = text.match(/\/Type\s*\/Page\b/g)
      if (matches && matches.length > 0) {
        pageCount = matches.length
      }
    }

    // Create the print_jobs record
    const filesJson = [{
      file_id: crypto.randomUUID(),
      filename: file.name,
      storage_path: storagePath,
      signed_url: signedUrl,
      pages_selected: 'All',
      copies: 1,
      color_mode: 'B&W',
      paper_size: 'A4',
      sides: 'Single',
      subtotal_paise: 200
    }]

    const { error: jobError } = await supabase
      .from('print_jobs')
      .insert({
        id: jobId,
        session_id: crypto.randomUUID(), // temporary session ID
        status: 'pending',
        files: filesJson,
        total_amount_paise: 200,
        estimated_seconds: 10 * pageCount
      })

    if (jobError) {
      console.error('Job insert error:', jobError)
      return NextResponse.json({ error: 'Failed to create job record' }, { status: 500 })
    }

    // Generate OTP
    const otp = Math.floor(1000 + Math.random() * 9000).toString()

    // Insert into otp_sessions
    const expiresAt = new Date(Date.now() + 15 * 60 * 1000).toISOString() // 15 mins validity
    const { error: otpError } = await supabase
      .from('otp_sessions')
      .insert({
        print_job_id: jobId,
        otp_code: otp,
        expires_at: expiresAt
      })

    if (otpError) {
      console.error('OTP insert error:', otpError)
      return NextResponse.json({ error: 'Failed to generate OTP' }, { status: 500 })
    }

    return NextResponse.json({
      job_id: jobId,
      otp: otp,
      expires_in: 900,
      page_count: pageCount,
      signed_url: signedUrl
    })

  } catch (error: any) {
    console.error('Upload handler error:', error)
    return NextResponse.json({ error: 'Internal Server Error' }, { status: 500 })
  }
}
